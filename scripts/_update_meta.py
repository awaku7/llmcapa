"""Refresh meta.json from Meta's official developer documentation.

Sources (Playwright live):
- Models: https://dev.meta.ai/docs/getting-started/models
- Pricing: https://dev.meta.ai/docs/pricing-rate-limits
- Image: https://dev.meta.ai/docs/image-generation and
  https://dev.meta.ai/docs/muse-image (image model roster)
- Top: https://dev.meta.ai/ (model lineup)
- Glimmer: https://dev.meta.ai/docs/muse-glimmer (version table),
  https://dev.meta.ai/docs/muse-glimmer/get-the-model (checkpoints),
  https://dev.meta.ai/docs/muse-glimmer/prompting (effort levels,
  knowledge cutoff), and the 1.0 launch post
  https://research.meta.ai/blog/introducing-muse-glimmer-open-agentic-model

This catalog covers Meta's own Model API (Muse family) only and never reads
OpenRouter. Llama weight distribution (Hugging Face etc.) and Azure-hosted
Llama records belong to other catalogs, not here.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

try:
    from scripts._computer_use_metadata import meta_computer_use_capability
    from scripts._metadata_loader import apply_context_window_overrides
except ModuleNotFoundError:  # Direct execution: python scripts/_update_meta.py
    from _computer_use_metadata import meta_computer_use_capability
    from _metadata_loader import apply_context_window_overrides

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src" / "llmcapa" / "data" / "meta.json"
OFFICIAL_HOME = "https://dev.meta.ai/"
OFFICIAL_MODELS = "https://dev.meta.ai/docs/models"
OFFICIAL_PRICING = "https://dev.meta.ai/docs/pricing-rate-limits"
OFFICIAL_PRODUCT = "https://dev.meta.ai/products/meta-model-api"
OFFICIAL_IMAGE_GENERATION = "https://dev.meta.ai/docs/image-generation"
OFFICIAL_MUSE_IMAGE = "https://dev.meta.ai/docs/muse-image"
OFFICIAL_GLIMMER = (
    "https://research.meta.ai/blog/introducing-muse-glimmer-open-agentic-model"
)
OFFICIAL_GLIMMER_DOCS = "https://dev.meta.ai/docs/muse-glimmer"
OFFICIAL_GLIMMER_GET_MODEL = "https://dev.meta.ai/docs/muse-glimmer/get-the-model"
OFFICIAL_GLIMMER_PROMPTING = "https://dev.meta.ai/docs/muse-glimmer/prompting"

# Muse Glimmer versions whose most specific official page is not the
# docs page's version table: 1.0 predates the table, so its record
# keeps the launch post as its source. Later versions are sourced
# from the version table itself.
GLIMMER_VERSION_SOURCES = {"1.0": OFFICIAL_GLIMMER}

# Official Standard / Contributor token pricing (USD / 1M tokens).
# Source: OFFICIAL_PRICING.
STANDARD = {"input": 1.25, "output": 4.25, "cached_input": 0.15}
CONTRIBUTOR = {"input": 0.10, "output": 0.20, "cached_input": 0.002}
WONDER_STANDARD = {"input": 4.0, "output": 20.0, "cached_input": 0.20}

DEPRECATED_MODEL_IDS = {
    # Meta announced removal from Model API and Muse Code pay-as-you-go on
    # 2026-12-16 at 08:00 PT. The scraper currently reads the model roster
    # and pricing, but does not parse retirement notices; keep these IDs here
    # until retirement status is derived from the official page.
    "muse-spark-1.2-contributor",
    "muse-spark-1.3-contributor",
}

OFFICIAL_REASONING = "https://dev.meta.ai/docs/reasoning"
OFFICIAL_TOOL_CALLING = "https://dev.meta.ai/docs/tool-calling"

BASE_URL = "https://api.meta.ai/v1"


def _visit(page, url: str):
    try:
        response = page.goto(url, wait_until="domcontentloaded", timeout=30_000)
    except PlaywrightTimeoutError:
        response = None
    try:
        page.locator("body").wait_for(state="visible", timeout=10_000)
        page.wait_for_load_state("networkidle", timeout=10_000)
    except PlaywrightTimeoutError:
        pass
    try:
        text = page.locator("body").inner_text(timeout=8_000)
    except PlaywrightTimeoutError:
        text = ""
    return (response.status if response else None), text


def parse_pricing(text: str) -> dict:
    """Extract Muse Wonder/Spark table pricing and specialty unit rates."""
    out: dict = {}
    normalized = re.sub(r"\s+", " ", text.replace("|", " "))
    lower = normalized.casefold()

    def price_columns(section: str) -> dict[str, tuple[float, float | None]]:
        rows: dict[str, tuple[float, float | None]] = {}
        pattern = re.compile(
            r"(Cached\s+input|Input|Output)\s+\$([0-9]+(?:\.[0-9]+)?)\s+"
            r"(\$[0-9]+(?:\.[0-9]+)?|Not available)",
            re.IGNORECASE,
        )
        for match in pattern.finditer(section):
            label = re.sub(r"\s+", " ", match.group(1)).lower()
            standard = float(match.group(2))
            contributor = (
                float(match.group(3)[1:]) if match.group(3).startswith("$") else None
            )
            rows[label] = (standard, contributor)
        return rows

    def pack(rows: dict[str, tuple[float, float | None]], column: int):
        input_price = rows.get("input", (None, None))[column]
        output_price = rows.get("output", (None, None))[column]
        cached_price = rows.get("cached input", (None, None))[column]
        if input_price is None or output_price is None:
            return None
        return {
            "cached_input": cached_price,
            "input": input_price,
            "output": output_price,
        }

    # Current Meta docs have separate Muse Wonder and Muse Spark sections, each
    # with Standard / Contributor table columns.
    pricing_start = lower.find("model pricing")
    if pricing_start >= 0:
        wonder_start = lower.find("muse wonder", pricing_start)
        spark_start = lower.find("muse spark", wonder_start + 1)
        notes_start = lower.find("token pricing notes", spark_start)
        if wonder_start >= 0 and spark_start > wonder_start:
            wonder = pack(price_columns(normalized[wonder_start:spark_start]), 0)
            if wonder:
                out["wonder"] = wonder
        if spark_start >= 0:
            spark_end = notes_start if notes_start > spark_start else len(normalized)
            spark_rows = price_columns(normalized[spark_start:spark_end])
            standard = pack(spark_rows, 0)
            contributor = pack(spark_rows, 1)
            if standard:
                out["standard"] = standard
            if contributor:
                out["contributor"] = contributor

    # Retain compatibility with the older prose-formatted docs.
    std = re.search(
        r"Standard pricing.*?Cached input \$([0-9.]+).*?Input \$([0-9.]+).*?Output \$([0-9.]+)",
        normalized,
        re.DOTALL,
    )
    if std and "standard" not in out:
        out["standard"] = {
            "cached_input": float(std.group(1)),
            "input": float(std.group(2)),
            "output": float(std.group(3)),
        }
    con = re.search(
        r"Contributor tier.*?Cached input \$([0-9.]+).*?Input \$([0-9.]+).*?Output \$([0-9.]+)",
        normalized,
        re.DOTALL,
    )
    if con and "contributor" not in out:
        out["contributor"] = {
            "cached_input": float(con.group(1)),
            "input": float(con.group(2)),
            "output": float(con.group(3)),
        }
    return out


def parse_product_page(text: str) -> dict[str, dict]:
    """Derive the Model API roster and per-model pricing.

    The product page's "Models and pricing" table lists every Model API
    model with its context window and token prices. In the rendered
    text each row is a model ID line, an optional note line, a context
    line such as "1M", and three price lines ("$1.25" or "-").
    Muse Ember 1.0 appears twice: the "<200k context" row is the base
    tier and the ">200k context" row is kept as the long-context tier.
    """
    lines = [line.strip() for line in text.splitlines()]
    try:
        start = next(
            i for i, line in enumerate(lines) if line.casefold() == "models and pricing"
        )
    except StopIteration:
        raise ValueError("product page has no Models and pricing table") from None
    entries: dict[str, dict] = {}
    current: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        if current is None:
            return
        notes: list[str] = []
        context: int | None = None
        prices: list[float | None] = []
        for line in buffer:
            match = re.fullmatch(r"(\d+(?:\.\d+)?)([MK])", line)
            if match and context is None:
                value = float(match.group(1))
                context = int(value * (1_000_000 if match.group(2) == "M" else 1_000))
            elif re.fullmatch(r"\$[\d.]+|-", line):
                prices.append(None if line == "-" else float(line[1:]))
            elif line:
                notes.append(line)
        if context is None and len(prices) < 3:
            # Other product-page tables (e.g. per-hour audio pricing) are
            # interleaved after the token table. They are handled separately,
            # so do not parse them as incomplete token-price rows.
            return
        if context is None or len(prices) != 3:
            raise ValueError(f"product page row for {current} is incomplete")
        entry = {
            "context": context,
            "note": " ".join(notes),
            "input": prices[0],
            "cached_input": prices[1],
            "output": prices[2],
            "long_context": None,
        }
        previous = entries.get(current)
        if previous is None:
            entries[current] = entry
        elif entry["note"].startswith(">"):
            previous["long_context"] = {
                "input": entry["input"],
                "cached_input": entry["cached_input"],
                "output": entry["output"],
            }
        else:
            raise ValueError(f"product page lists {current} twice")

    # Playwright exposes table cells as tab-separated text. Keep the parser
    # compatible with the earlier one-cell-per-line representation, but split
    # rendered rows so the model roster and prices remain visible to it.
    for raw_line in lines[start + 1 :]:
        for cell in raw_line.split("\t"):
            line = cell.strip()
            if not line:
                continue
            if re.fullmatch(r"muse-[a-z0-9.\-]+", line):
                flush()
                current = line
                buffer = []
            elif current is not None:
                buffer.append(line)
    flush()
    if not entries:
        raise ValueError("product page lists no models")
    return entries


def _product_display_name(model_id: str) -> str:
    """Build the catalog display name for a product-page model ID."""
    parts = model_id.split("-")
    family = parts[1].capitalize()
    rest = parts[2:]
    contributor = "contributor" in rest
    full = "full" in rest
    version_bits = [part for part in rest if part not in ("contributor", "full")]
    version = ".".join(
        piece for bit in version_bits for piece in bit.split(".") if piece
    )
    name = f"Meta: Muse {family}"
    if full:
        name += " Full"
    name += f" {version}"
    if contributor:
        name += " Contributor"
    return name


def parse_models_page(text: str) -> dict:
    """Extract model metadata from legacy tables and the current prose page."""
    out: dict = {}
    normalized = re.sub(r"\s+", " ", text.replace("|", " "))
    for match in re.finditer(
        r"(muse-[\w.\-]+)\s+(?:(?:Standard|Contributor)\s+)?(.+?)\s+Text\s+([\d,]+)\s+tokens",
        normalized,
    ):
        model_id, modalities, context = match.groups()
        out[model_id] = {
            "input": modalities.strip(),
            "output": "Text",
            "context": int(context.replace(",", "")),
        }

    # The current official page describes Muse Wonder and Muse Spark in prose.
    # Both model families are explicitly documented with 1,048,576-token context.
    lower = normalized.casefold()
    million_context = "1,048,576-token context window" in lower
    if "muse-wonder-1.0" in lower and million_context:
        out["muse-wonder-1.0"] = {
            "input": "Text, image, video, audio, and PDF",
            "output": "Text",
            "context": 1_048_576,
        }
    if million_context:
        for model_id in (
            "muse-spark-1.3",
            "muse-spark-1.3-contributor",
            "muse-spark-1.2",
            "muse-spark-1.2-contributor",
            "muse-spark-1.1",
        ):
            if model_id in lower:
                out[model_id] = {
                    "input": "Text, image, video, audio, and PDF",
                    "output": "Text",
                    "context": 1_048_576,
                }
    return out


def parse_image_generation_page(text: str) -> dict:
    """Extract explicit Muse Image endpoint capability values."""
    normalized = text.replace("\u00a0", " ")
    result: dict[str, object] = {}

    count = re.search(
        r"\bn:\s*number of images to return,\s*1\s*to\s*(\d+)",
        normalized,
        re.IGNORECASE,
    )
    if count:
        result["max_outputs"] = int(count.group(1))

    output_line = re.search(r"(?im)^\s*[•*-]?\s*output_format:\s*(.+)$", normalized)
    if output_line:
        formats = re.findall(
            r"\"(webp|png|jpeg)\"", output_line.group(1), re.IGNORECASE
        )
        if formats:
            result["output_formats"] = list(dict.fromkeys(x.lower() for x in formats))

    response_line = re.search(r"(?im)^\s*[•*-]?\s*response_format:\s*(.+)$", normalized)
    if response_line:
        formats = re.findall(
            r"\"(b64_json|url)\"", response_line.group(1), re.IGNORECASE
        )
        if formats:
            result["response_formats"] = list(dict.fromkeys(x.lower() for x in formats))

    if re.search(r"background:.*always opaque", normalized, re.IGNORECASE | re.DOTALL):
        result["supports_transparent_background"] = False
        result["background_values"] = ["opaque"]

    if re.search(r"set stream:\s*true", normalized, re.IGNORECASE):
        result["supports_streaming"] = True

    if "/v1/images/generations" in normalized and "/v1/images/edits" in normalized:
        result["endpoints"] = {
            "responses_image_tool": "Responses API" in normalized,
            "image_api_generations": True,
            "image_api_edits": True,
            "chat_completions": False,
        }

    reasoning_line = re.search(
        r"(?im)^\s*[•*-]?\s*reasoning_strength:\s*(.+)$", normalized
    )
    if reasoning_line:
        values = re.findall(r"\"(low|high)\"", reasoning_line.group(1), re.IGNORECASE)
        if values:
            result["reasoning_strength_values"] = list(
                dict.fromkeys(x.lower() for x in values)
            )

    return result


_EFFORT_TOKEN = re.compile(r'"(none|minimal|low|medium|high|xhigh|max)"')
_MODEL_ID_TOKEN = re.compile(r"muse-[a-z]+-[0-9.]+(?:-contributor)?")


def parse_reasoning_efforts(text: str) -> dict:
    """Parse the official reasoning page's reasoning_effort table.

    Returns {"values": [...], "max_models": {...}, "max_excluded": {...}}:
    the base values every Muse reasoning model accepts (in the page's
    order, without values the page says are not supported), plus the
    models the page names as supporting "max" and the variants it
    excludes from "max".
    """
    normalized = re.sub(r"\s+", " ", text)
    start = normalized.find("choose depth")
    if start < 0:
        raise ValueError("Meta reasoning page has no reasoning_effort table")
    end = normalized.find("Higher effort means more reasoning", start)
    region = normalized[start : end if end > start else len(normalized)]
    tokens: list[tuple[str, int, int]] = []
    seen: set[str] = set()
    for match in _EFFORT_TOKEN.finditer(region):
        if match.group(1) not in seen:
            seen.add(match.group(1))
            tokens.append((match.group(1), match.start(), match.end()))
    if not tokens:
        raise ValueError("Meta reasoning page lists no reasoning_effort values")
    values: list[str] = []
    max_models: set[str] = set()
    max_excluded: set[str] = set()
    for index, (value, _start, token_end) in enumerate(tokens):
        segment_end = tokens[index + 1][1] if index + 1 < len(tokens) else len(region)
        segment = region[token_end:segment_end]
        if "not supported" in segment.casefold():
            continue
        if value == "max":
            supported = segment.split("not available with")[0]
            max_models = set(_MODEL_ID_TOKEN.findall(supported))
            if "not available with" in segment:
                max_excluded = set(
                    _MODEL_ID_TOKEN.findall(segment.split("not available with")[1])
                )
            if not max_models:
                raise ValueError(
                    "Meta reasoning page does not name the models supporting max"
                )
            continue
        values.append(value)
    if not values:
        raise ValueError("Meta reasoning page lists no supported effort values")
    return {"values": values, "max_models": max_models, "max_excluded": max_excluded}


def reasoning_effort_values(reasoning: dict, model_id: str) -> list[str]:
    """The documented reasoning_effort values for one model."""
    values = list(reasoning["values"])
    if (
        model_id in reasoning["max_models"]
        and model_id not in reasoning["max_excluded"]
    ):
        values.append("max")
    return values


def parse_tool_search(text: str) -> bool:
    """Whether the official tool-calling page documents tool search.

    Meta's tool-calling documentation describes the built-in
    ``tool_search`` tool together with the ``defer_loading`` marker for
    deferred tools. Both markers must be present; a page that no longer
    documents the mechanism yields False so support stays unset.
    """
    normalized = re.sub(r"\s+", " ", text).casefold()
    return "tool_search" in normalized and "defer_loading" in normalized


def meta_tool_search_support(row: dict, tool_search_documented: bool) -> bool | None:
    """Return tool search support for a Meta catalog row, or None if unknown.

    Meta's official tool-calling documentation states that tool search
    runs on the Responses API and the Messages API with any model that
    supports tool calling (https://dev.meta.ai/docs/tool-calling,
    checked 2026-12-16). Rows the Model API does not serve -- the
    open-weight Muse Glimmer and the subscription-only Muse Wonder
    Full, which carry no Model API endpoint -- and rows without
    function calling (Muse Image, Muse Voice Transcribe) stay unknown.
    """
    if not tool_search_documented:
        return None
    endpoints = (row.get("extra") or {}).get("endpoints") or []
    if not any(endpoint.get("base_url") == BASE_URL for endpoint in endpoints):
        return None
    if row.get("supports_function_calling") is not True:
        return None
    return True


_GLIMMER_VERSION_CELL = re.compile(r"Muse Glimmer (\d+\.\d+)")
_GLIMMER_TABLE_LABELS = (
    "Parameters",
    "Input",
    "Output",
    "Context window",
    "Chat format",
    "Checkpoints",
    "Hugging Face",
)
_GLIMMER_REQUIRED_ROWS = ("Parameters", "Input", "Output", "Context window")
_GLIMMER_MODALITIES = {
    "text": "text",
    "image": "image",
    "images": "image",
    "video": "video",
    "audio": "audio",
    "file": "file",
    "files": "file",
    "pdf": "file",
}
_GLIMMER_MODALITY_ORDER = ("text", "image", "video", "file", "audio")
_GLIMMER_EFFORT_VALUES = (
    "none",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
)


def _glimmer_cells(text: str) -> list[str]:
    """Flatten rendered page text into a stream of table cells.

    Playwright exposes table cells as tab-separated text; the earlier
    one-cell-per-line representation flattens the same way.
    """
    cells: list[str] = []
    for raw_line in text.splitlines():
        for cell in raw_line.split("\t"):
            cell = cell.strip()
            if cell:
                cells.append(cell)
    return cells


def parse_glimmer_versions(text: str) -> dict[str, dict[str, str]]:
    """Parse the version table on the Muse Glimmer docs page.

    Returns {version: {row label: cell text}} in table order. The table
    is the roster of Muse Glimmer versions: a version Meta adds to the
    table is picked up by the next refresh, and a table whose required
    rows cannot be read raises instead of silently dropping a version.
    """
    cells = _glimmer_cells(text)
    start = 0
    while start < len(cells):
        if _GLIMMER_VERSION_CELL.fullmatch(cells[start]) is None:
            start += 1
            continue
        versions: list[str] = []
        index = start
        while index < len(cells):
            match = _GLIMMER_VERSION_CELL.fullmatch(cells[index])
            if match is None:
                break
            versions.append(match.group(1))
            index += 1
        rows: dict[str, list[str]] = {}
        cursor = index
        while cursor < len(cells) and cells[cursor] in _GLIMMER_TABLE_LABELS:
            label = cells[cursor]
            values = cells[cursor + 1 : cursor + 1 + len(versions)]
            if len(values) < len(versions):
                break
            rows[label] = values
            cursor += 1 + len(versions)
        if all(label in rows for label in _GLIMMER_REQUIRED_ROWS):
            return {
                version: {label: rows[label][i] for label in rows}
                for i, version in enumerate(versions)
            }
        start = index
    raise ValueError("Glimmer docs page lists no version table")


_GLIMMER_REPO = re.compile(r"meta-models/(Muse-Glimmer[-\w.]*)")
_GLIMMER_BASE_REPO = re.compile(r"Muse-Glimmer-\d+(?:\.\d+)?B")
_GLIMMER_VERSIONED_BASE_REPO = re.compile(r"Muse-Glimmer-(\d+\.\d+)-\d+(?:\.\d+)?B")


def parse_glimmer_repos(text: str) -> list[str]:
    """The Muse Glimmer checkpoint repositories the docs name, in order."""
    repos: list[str] = []
    for match in _GLIMMER_REPO.finditer(text):
        repo = match.group(1).rstrip(".")
        if repo not in repos:
            repos.append(repo)
    return repos


def glimmer_base_repos(
    versions: dict[str, dict[str, str]], repos: list[str]
) -> dict[str, str]:
    """Map each version to its base (full-precision) checkpoint repository.

    The base repository is named after the version and size alone
    (Muse-Glimmer-1.5-30B); quantized and draft checkpoints carry extra
    suffixes. The original release's repository carries no version
    (Muse-Glimmer-30B) and belongs to the one version without a
    versioned repository. Anything ambiguous raises: a catalog model
    ID is never guessed.
    """
    versioned: dict[str, str] = {}
    unversioned: list[str] = []
    for repo in repos:
        match = _GLIMMER_VERSIONED_BASE_REPO.fullmatch(repo)
        if match:
            versioned.setdefault(match.group(1), repo)
        elif _GLIMMER_BASE_REPO.fullmatch(repo):
            unversioned.append(repo)
    bases: dict[str, str] = {}
    unassigned: list[str] = []
    for version in versions:
        if version in versioned:
            bases[version] = versioned[version]
        else:
            unassigned.append(version)
    if unassigned:
        if len(unassigned) == 1 and len(unversioned) == 1:
            bases[unassigned[0]] = unversioned[0]
        else:
            raise ValueError(
                "cannot tell which Hugging Face repository belongs to "
                "Muse Glimmer " + ", ".join(unassigned)
            )
    return bases


_GLIMMER_RETIREMENT = re.compile(
    r"Muse Glimmer (\d+\.\d+)\s+(?:is|was|has been|will be)\s+"
    r"(?:deprecated|retired|discontinued)\b"
    r"|Muse Glimmer (\d+\.\d+)[^.]{0,80}?\bno longer "
    r"(?:available|offered|supported)\b",
    re.IGNORECASE,
)


def parse_glimmer_retired(text: str) -> set[str]:
    """Versions the docs explicitly retire, deprecate, or discontinue.

    An explicit statement marks the version's own row deprecated. A
    version that disappears from the table altogether is retired by
    its absence instead (see retire_unlisted_records); both routes
    end at the same deprecated record.
    """
    normalized = re.sub(r"\s+", " ", text)
    retired: set[str] = set()
    for match in _GLIMMER_RETIREMENT.finditer(normalized):
        version = match.group(1) or match.group(2)
        if version:
            retired.add(version)
    return retired


def parse_glimmer_prompting(text: str) -> dict[str, dict]:
    """Per-version reasoning_effort values and knowledge cutoff.

    The prompting guide is organised by version: a line that names a
    single version opens that version's section, and facts are only
    attributed within their own section. A version gets effort values
    only when its section documents a reasoning_effort value table (the
    named levels with their reasoning strengths); a version whose
    section controls reasoning through the chat template instead (the
    reasoning_strength argument) gets none. The knowledge cutoff is
    read from the "Knowledge cutoff: YYYY-MM-DD" line the guide shows
    in the version's rendered system message.
    """
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        named = set(_GLIMMER_VERSION_CELL.findall(line))
        if len(named) == 1 and (
            len(line) <= 90
            or line.lstrip("# ").startswith("Muse Glimmer")
            or "get the most out of" in line
        ):
            current = next(iter(named))
            sections.setdefault(current, [])
            continue
        if current is not None:
            sections[current].append(line)
    out: dict[str, dict] = {}
    for version, lines in sections.items():
        entry: dict = {}
        values: list[str] = []
        if any("reasoning_effort" in line for line in lines):
            for line in lines:
                cells = [
                    cell.strip() for cell in re.split(r"\t|\|", line) if cell.strip()
                ]
                if len(cells) < 2 or not cells[1].strip("`\"' ").isdigit():
                    continue
                head = re.sub(r"\s*\(default\)\s*$", "", cells[0])
                head = head.strip("`\"' ").casefold()
                if head in _GLIMMER_EFFORT_VALUES and head not in values:
                    values.append(head)
        if values:
            entry["reasoning_effort_values"] = values
        for line in lines:
            match = re.search(r"Knowledge cutoff:\s*(\d{4}-\d{2}-\d{2})", line)
            if match:
                entry["knowledge_cutoff"] = match.group(1)
                break
        if entry:
            out[version] = entry
    return out


def _glimmer_modalities(cell: str) -> list[str]:
    """Map a version table Input/Output cell to catalog modalities."""
    found: set[str] = set()
    for token in re.split(r",|\band\b", cell.casefold()):
        token = token.strip()
        if not token:
            continue
        modality = _GLIMMER_MODALITIES.get(token)
        if modality is None:
            raise ValueError(f"Glimmer docs page names an unknown modality: {token}")
        found.add(modality)
    return [name for name in _GLIMMER_MODALITY_ORDER if name in found]


def _glimmer_context(cell: str) -> int:
    """The exact token count a Context window cell states, else 0.

    Approximate cells ("128K tokens by default; longer contexts
    supported") state no exact count and stay 0 here; the cited
    context-window override fills those in.
    """
    match = re.search(r"([\d,]+)\s*tokens", cell) or re.search(r"([\d,]+)-token", cell)
    if match is None:
        return 0
    return int(match.group(1).replace(",", ""))


def glimmer_row(
    version: str,
    entry: dict[str, str],
    repo: str,
    prompting: dict,
    retired: set[str],
) -> dict:
    """Build one Muse Glimmer catalog row from the parsed docs pages."""
    inputs = _glimmer_modalities(entry["Input"])
    params = re.search(r"(\d+(?:\.\d+)?)\s*B\b", entry["Parameters"])
    if params is None:
        raise ValueError(f"Glimmer docs page gives no parameter count for {version}")
    effort_values = prompting.get("reasoning_effort_values") or []
    row = {
        "provider": "meta",
        "model_id": repo.lower(),
        "display_name": "Meta: " + repo.replace("-", " "),
        "context_window": _glimmer_context(entry["Context window"]),
        "max_output_tokens": 0,
        "input_modalities": inputs,
        "output_modalities": _glimmer_modalities(entry["Output"]),
        "supports_function_calling": True,
        "supports_json_mode": True,
        "supports_streaming": True,
        "supports_vision": "image" in inputs,
        "supports_reasoning": True,
        "supports_chat_completion": True,
        "supports_responses_api": False,
        "supports_reasoning_effort": bool(effort_values),
        "supports_thinking_budget": False,
        "supports_anthropic_api": False,
        "supports_google_api": False,
        "supports_fim": False,
        "license_type": "open",
        "tokenizer_name": "",
        "knowledge_cutoff": prompting.get("knowledge_cutoff"),
        "deprecated": version in retired or repo.lower() in DEPRECATED_MODEL_IDS,
        "aliases": [],
        "supports_realtime": False,
        "supports_json_schema": True,
        "extra": {
            "source": GLIMMER_VERSION_SOURCES.get(version, OFFICIAL_GLIMMER_DOCS),
            "license": "Apache 2.0",
            "params": f"{params.group(1)}B",
            "distribution": "open weights (Hugging Face) for local agents",
            "note": "no Meta API token pricing; third-party hosted prices vary",
        },
    }
    if effort_values:
        row["reasoning_effort_values"] = effort_values
    return row


def build_glimmer_rows(
    versions: dict[str, dict[str, str]],
    repos: list[str],
    retired: set[str],
    prompting: dict[str, dict],
) -> list[dict]:
    """One catalog row per version in the docs page's version table."""
    bases = glimmer_base_repos(versions, repos)
    return [
        glimmer_row(version, entry, bases[version], prompting.get(version, {}), retired)
        for version, entry in versions.items()
    ]


_ROSTER_FAMILIES = ("muse-glimmer", "muse-voice-transcribe", "muse-image")


def retire_unlisted_records(models: list[dict], existing: list[dict]) -> list[str]:
    """Carry records the rosters no longer list forward as retired.

    Muse Glimmer, Muse Voice Transcribe, and Muse Image records are
    derived from docs rosters rather than the Model API product table.
    Absence from a roster that parsed successfully is retirement: the
    existing record is carried into the output marked deprecated,
    which is how this catalog records a retirement (refresh_catalogs
    drops deprecated rows and tombstones them in retired_models.json).
    A roster that cannot be read at all never reaches this point: the
    page checks and parsers raise first, so a broken page retires
    nothing. Returns the IDs this call newly marks retired.
    """
    new_ids = {model.get("model_id") for model in models}
    retired: list[str] = []
    for model in existing:
        model_id = str(model.get("model_id", ""))
        if not model_id.startswith(_ROSTER_FAMILIES) or model_id in new_ids:
            continue
        row = dict(model)
        if row.get("deprecated") is not True:
            retired.append(model_id)
        row["deprecated"] = True
        models.append(row)
    return sorted(retired)


def _explicitly_retired(text: str, subject: str) -> bool:
    """Whether the text explicitly retires the model `subject` names.

    `subject` is a regular expression for the model's documented ID or
    name (matched against casefolded text). Only an explicit statement
    counts, and the span between the name and the retirement word
    cannot cross a sentence boundary or another version number, so one
    version's retirement never marks a sibling. This covers models
    the roster still lists; a model that disappears from its roster
    altogether is retired by its absence (see
    retire_unlisted_records). DEPRECATED_MODEL_IDS remains the
    backstop for notices in places these expressions do not cover.
    """
    normalized = re.sub(r"\s+", " ", text).casefold()
    return bool(
        re.search(
            subject + r"[^.0-9]{0,60}?\b(?:deprecated|retired|discontinued)\b"
            r"|"
            + subject
            + r"[^.0-9]{0,60}?\bno longer (?:available|offered|supported)\b",
            normalized,
        )
    )


def _family_retired(model_id: str, subjects: list[str], texts: list[str]) -> bool:
    if model_id in DEPRECATED_MODEL_IDS:
        return True
    return any(
        _explicitly_retired(text, subject) for text in texts for subject in subjects
    )


_VOICE_MODEL_ID = re.compile(r"muse-voice-transcribe-\d+(?:\.\d+)*")
_VOICE_PRICE = re.compile(r"Audio processed\s*\$([0-9]+(?:\.[0-9]+)?)\s*per hour")


def parse_voice_transcribe(text: str) -> list[dict]:
    """The Muse Voice Transcribe models and rate on the pricing page.

    The pricing page names the model (its rate-limits table lists
    muse-voice-transcribe-1.0) and states the family's rate ("Audio
    processed $0.18 per hour"). Returns one entry per model ID found,
    with price_per_hour None when the page states no rate: the rate is
    never filled in from a default.
    """
    normalized = re.sub(r"\s+", " ", text.replace("|", " "))
    model_ids: list[str] = []
    for match in _VOICE_MODEL_ID.finditer(normalized):
        if match.group(0) not in model_ids:
            model_ids.append(match.group(0))
    price_match = _VOICE_PRICE.search(normalized)
    price = float(price_match.group(1)) if price_match else None
    return [{"model_id": model_id, "price_per_hour": price} for model_id in model_ids]


def _voice_retired(model_id: str, *texts: str) -> bool:
    version = model_id.removeprefix("muse-voice-transcribe-")
    subjects = [
        re.escape(model_id),
        rf"muse voice transcribe {re.escape(version)}",
        rf"muse voice transcribe {version.split('.')[0]}\b",
    ]
    return _family_retired(model_id, subjects, list(texts))


def voice_transcribe_row(entry: dict, retired: bool, aliases: list[str]) -> dict:
    """Build one Muse Voice Transcribe catalog row from the pricing page."""
    model_id = entry["model_id"]
    version = model_id.removeprefix("muse-voice-transcribe-")
    extra: dict = {"source": OFFICIAL_PRICING}
    if entry["price_per_hour"] is not None:
        extra["price_per_hour"] = entry["price_per_hour"]
    extra["unit"] = "hour"
    extra["unit_detail"] = "minutes of audio processed"
    extra["endpoints"] = [
        {
            "base_url": BASE_URL,
            "protocol": "openai-compatible",
            "auth": "bearer",
            "source": OFFICIAL_MODELS,
        }
    ]
    return {
        "provider": "meta",
        "model_id": model_id,
        "display_name": f"Meta: Muse Voice Transcribe {version}",
        "context_window": 0,
        "max_output_tokens": 0,
        "input_modalities": ["audio", "speech"],
        "output_modalities": ["text"],
        "supports_function_calling": False,
        "supports_json_mode": False,
        "supports_streaming": True,
        "supports_vision": False,
        "supports_reasoning": False,
        "supports_chat_completion": False,
        "supports_responses_api": False,
        "supports_reasoning_effort": False,
        "supports_thinking_budget": False,
        "supports_anthropic_api": False,
        "supports_google_api": False,
        "supports_fim": False,
        "license_type": "api",
        "tokenizer_name": "",
        "knowledge_cutoff": None,
        "deprecated": retired,
        "aliases": aliases,
        "supports_realtime": False,
        "extra": extra,
    }


_IMAGE_MODEL_ID = re.compile(r"muse-image-\d+(?:\.\d+)*")
_IMAGE_PRICE = re.compile(r"\$([0-9]+(?:\.[0-9]+)?)\s*per image")


def parse_image_model_ids(*texts: str) -> list[str]:
    """The Muse Image model IDs the official docs name, in order."""
    model_ids: list[str] = []
    for text in texts:
        for match in _IMAGE_MODEL_ID.finditer(text):
            if match.group(0) not in model_ids:
                model_ids.append(match.group(0))
    return model_ids


def image_roster(
    image_status: int | None,
    image_text: str,
    muse_image_status: int | None,
    muse_image_text: str,
) -> list[str]:
    """The Muse Image roster, from both official image docs pages.

    The two pages together are the roster, so both must have rendered
    and each must name at least one model. A page that failed to load
    is a failed roster, not evidence that its models retired: the
    refresh stops here instead of retiring them by absence.
    """
    if image_status != 200 or muse_image_status != 200:
        raise RuntimeError("official Meta image docs did not render")
    if not parse_image_model_ids(image_text) or not parse_image_model_ids(
        muse_image_text
    ):
        raise RuntimeError("official Meta image docs name no Muse Image model")
    return parse_image_model_ids(image_text, muse_image_text)


def parse_image_prices(text: str) -> dict[str, float]:
    """Per-model Muse Image prices from the pricing page's table.

    The table pairs each model ID with its rate ("muse-image-2.0 ...
    $0.01 per image"); the price nearest after each ID is that model's,
    and the search stops at the next model ID so a price is never
    borrowed from another model's row.
    A model the table does not price stays absent: its price is never
    filled in from a default.
    """
    normalized = re.sub(r"\s+", " ", text.replace("|", " "))
    prices: dict[str, float] = {}
    matches = list(_IMAGE_MODEL_ID.finditer(normalized))
    for index, match in enumerate(matches):
        window_end = match.end() + 120
        if index + 1 < len(matches):
            window_end = min(window_end, matches[index + 1].start())
        price = _IMAGE_PRICE.search(normalized, match.end(), window_end)
        if price:
            prices.setdefault(match.group(0), float(price.group(1)))
    return prices


def _image_retired(model_id: str, *texts: str) -> bool:
    major = model_id.removeprefix("muse-image-").split(".")[0]
    subjects = [
        re.escape(model_id),
        rf"muse image {major}\.\d+",
        rf"muse image {major}\b",
    ]
    return _family_retired(model_id, subjects, list(texts))


def image_row(
    model_id: str,
    capability: dict | None,
    price: float | None,
    retired: bool,
) -> dict:
    """Build one Muse Image catalog row.

    `capability` is the detailed profile parsed from the
    image-generation page and is passed only for the model that page
    documents; other versions get the family's documented basics
    (generation and editing from text and image input), and the
    reasoning and streaming flags that profile supports stay off.
    """
    image: dict = {
        "generation": True,
        "editing": True,
        "accepts_text_prompt": True,
        "accepts_image_input": True,
    }
    if capability is not None:
        image.update(capability)
    extra: dict = {"source": OFFICIAL_PRICING}
    if price is not None:
        extra["price_per_image"] = price
    extra["unit"] = "image"
    extra["endpoints"] = [
        {
            "base_url": BASE_URL,
            "protocol": "openai-compatible",
            "auth": "bearer",
            "source": OFFICIAL_MODELS,
        }
    ]
    return {
        "provider": "meta",
        "model_id": model_id,
        "display_name": "Meta: Muse Image " + model_id.removeprefix("muse-image-"),
        "context_window": 0,
        "max_output_tokens": 0,
        "input_modalities": ["text", "image"],
        "output_modalities": ["image"],
        "supports_function_calling": False,
        "supports_json_mode": False,
        "supports_streaming": bool(
            capability and capability.get("supports_streaming", False)
        ),
        "supports_vision": True,
        "supports_reasoning": capability is not None,
        "supports_chat_completion": False,
        "supports_responses_api": False,
        "supports_reasoning_effort": False,
        "supports_thinking_budget": False,
        "supports_anthropic_api": False,
        "supports_google_api": False,
        "supports_fim": False,
        "license_type": "api",
        "tokenizer_name": "",
        "knowledge_cutoff": None,
        "deprecated": retired,
        "aliases": [],
        "supports_realtime": False,
        "image": image,
        "extra": extra,
    }


def spark_row(
    *,
    model_id: str,
    display: str,
    tier: str,
    table: dict,
    reasoning: dict,
    pricing: dict | None = None,
    input_modalities: list | None = None,
) -> dict:
    if pricing is None:
        pricing = STANDARD if tier == "standard" else CONTRIBUTOR
    if input_modalities is None:
        input_modalities = ["text", "image", "video", "file", "audio"]
    row = {
        "provider": "meta",
        "model_id": model_id,
        "display_name": display,
        "context_window": table.get("context", 0),
        "max_output_tokens": 0,
        "input_modalities": input_modalities,
        "output_modalities": ["text"],
        "supports_function_calling": True,
        "supports_json_mode": True,
        "supports_streaming": True,
        "supports_vision": "image" in input_modalities,
        "supports_reasoning": True,
        "supports_chat_completion": True,
        "supports_responses_api": True,
        "supports_reasoning_effort": True,
        "supports_thinking_budget": False,
        "supports_anthropic_api": False,
        "supports_google_api": False,
        "supports_fim": False,
        "license_type": "api",
        "tokenizer_name": "",
        "knowledge_cutoff": None,
        "pricing": {
            "input_per_1m": pricing["input"],
            "output_per_1m": pricing["output"],
            "currency": "USD",
        },
        "deprecated": model_id in DEPRECATED_MODEL_IDS,
        "aliases": [],
        "supports_realtime": False,
        "supports_json_schema": True,
        "extra": {
            "source": OFFICIAL_PRICING,
            "models_page": OFFICIAL_MODELS,
            "tier": tier,
            "cached_input_per_1m": pricing["cached_input"],
            "endpoints": [
                {
                    "base_url": BASE_URL,
                    "protocol": "openai-compatible",
                    "auth": "bearer",
                    "source": OFFICIAL_MODELS,
                }
            ],
        },
    }
    row["reasoning_effort_values"] = reasoning_effort_values(reasoning, model_id)
    computer_use = meta_computer_use_capability(model_id)
    if computer_use is not None:
        row["computer_use"] = computer_use
    return row


def build() -> tuple[list[dict], dict]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(user_agent="llmcapa-provider-updater/1.0")
        page = context.new_page()
        home_status, home_text = _visit(page, OFFICIAL_HOME)
        models_status, models_text = _visit(page, OFFICIAL_MODELS)
        pricing_status, pricing_text = _visit(page, OFFICIAL_PRICING)
        image_status, image_text = _visit(page, OFFICIAL_IMAGE_GENERATION)
        muse_image_status, muse_image_text = _visit(page, OFFICIAL_MUSE_IMAGE)
        _, glimmer_text = _visit(page, OFFICIAL_GLIMMER)
        glimmer_docs_status, glimmer_docs_text = _visit(page, OFFICIAL_GLIMMER_DOCS)
        glimmer_get_model_status, glimmer_get_model_text = _visit(
            page, OFFICIAL_GLIMMER_GET_MODEL
        )
        glimmer_prompting_status, glimmer_prompting_text = _visit(
            page, OFFICIAL_GLIMMER_PROMPTING
        )
        product_status, product_text = _visit(page, OFFICIAL_PRODUCT)
        reasoning_status, reasoning_text = _visit(page, OFFICIAL_REASONING)
        tool_calling_status, tool_calling_text = _visit(page, OFFICIAL_TOOL_CALLING)
        browser.close()

    models_lower = models_text.casefold()
    if (
        models_status != 200
        or "muse-spark-1.3" not in models_lower
        or "muse-wonder-1.0" not in models_lower
    ):
        raise RuntimeError(
            "official Meta models page did not render the current model list"
        )
    pricing_lower = pricing_text.casefold()
    if pricing_status != 200 or "per 1m tokens" not in pricing_lower:
        raise RuntimeError(
            "official Meta pricing page did not render current token rates"
        )

    if reasoning_status != 200:
        raise RuntimeError("official Meta reasoning page did not render")
    try:
        reasoning = parse_reasoning_efforts(reasoning_text)
    except ValueError as exc:
        raise RuntimeError(
            "official Meta reasoning page did not render the effort table"
        ) from exc

    tool_search_documented = tool_calling_status == 200 and parse_tool_search(
        tool_calling_text
    )

    table = parse_models_page(models_text)
    prices = parse_pricing(pricing_text)
    image_capability = parse_image_generation_page(image_text)
    if image_status == 200 and image_capability:
        image_capability["source_url"] = OFFICIAL_IMAGE_GENERATION
        image_capability["checked_at"] = datetime.now(timezone.utc).date().isoformat()
        image_capability["status"] = "documented"
    if product_status != 200:
        raise RuntimeError("official Meta product page did not render")
    try:
        product = parse_product_page(product_text)
    except ValueError as exc:
        raise RuntimeError(
            "official Meta product page did not render the model table"
        ) from exc
    std = prices.get("standard", STANDARD)
    con = prices.get("contributor", CONTRIBUTOR)
    wonder_prices = prices.get("wonder", WONDER_STANDARD)

    models: list[dict] = []
    for mid, entry in product.items():
        tier = "contributor" if mid.endswith("-contributor") else "standard"
        entry_table = dict(table.get(mid, {}))
        if not entry_table.get("context"):
            entry_table["context"] = entry["context"]
        if entry["input"] is not None:
            row_pricing = {
                "input": entry["input"],
                "output": entry["output"],
                "cached_input": entry["cached_input"],
            }
        elif mid == "muse-wonder-1.0":
            row_pricing = wonder_prices
        else:
            row_pricing = std if tier == "standard" else con
        row = spark_row(
            model_id=mid,
            display=_product_display_name(mid),
            tier=tier,
            table=entry_table,
            reasoning=reasoning,
            pricing=row_pricing,
            input_modalities=(["text"] if mid.startswith("muse-ember-") else None),
        )
        if entry["input"] is None:
            # Subscription-only model (e.g. Muse Wonder Full in the
            # Muse app): no token pricing to record, and it is not a
            # Model API model, so no API endpoint or API support flags.
            row.pop("pricing", None)
            row["extra"].pop("cached_input_per_1m", None)
            row["extra"].pop("endpoints", None)
            row["supports_chat_completion"] = False
            row["supports_responses_api"] = False
        if entry["note"]:
            row["extra"]["product_note"] = entry["note"]
        if entry["long_context"] is not None:
            row["extra"]["pricing_over_200k_context"] = {
                "input_per_1m": entry["long_context"]["input"],
                "output_per_1m": entry["long_context"]["output"],
                "cached_input_per_1m": entry["long_context"]["cached_input"],
                "currency": "USD",
            }
        if mid == "muse-wonder-1.0":
            row["extra"]["preview"] = True
        models.append(row)

    # Muse Glimmer: Apache 2.0 open weights for local agents (no API
    # pricing). The docs page's version table is the roster: one row
    # per version, so a version Meta adds to the table is picked up
    # by the next refresh.
    if glimmer_docs_status != 200:
        raise RuntimeError("official Meta Muse Glimmer docs page did not render")
    if glimmer_get_model_status != 200:
        raise RuntimeError("official Meta Muse Glimmer download page did not render")
    try:
        glimmer_versions = parse_glimmer_versions(glimmer_docs_text)
        glimmer_rows = build_glimmer_rows(
            glimmer_versions,
            parse_glimmer_repos(glimmer_get_model_text),
            parse_glimmer_retired(glimmer_docs_text),
            (
                parse_glimmer_prompting(glimmer_prompting_text)
                if glimmer_prompting_status == 200
                else {}
            ),
        )
    except ValueError as exc:
        raise RuntimeError(
            "official Meta Muse Glimmer docs could not be parsed into records"
        ) from exc
    models.extend(glimmer_rows)

    # Muse Voice Transcribe: billed per audio hour, not per token. The
    # pricing page is the roster: it names the model and states the
    # rate, and a rate it does not state stays unset, never defaulted.
    # The unversioned ID the catalog used before the pricing page
    # listed the model with its version stays as an alias on the first
    # row so existing lookups keep resolving.
    voice_entries = parse_voice_transcribe(pricing_text)
    if not voice_entries:
        raise RuntimeError(
            "official Meta pricing page names no Muse Voice Transcribe model"
        )
    for index, entry in enumerate(voice_entries):
        models.append(
            voice_transcribe_row(
                entry,
                retired=_voice_retired(entry["model_id"], pricing_text, models_text),
                aliases=["muse-voice-transcribe"] if index == 0 else [],
            )
        )

    # Muse Image: billed per generated image, not per token. The image
    # docs pages are the roster and the pricing page's table states
    # each model's rate; a rate it does not state stays unset. The
    # detailed capability profile parsed from the image-generation
    # page belongs to the model that page documents (the first it
    # names); other versions get the family's documented basics.
    image_ids = image_roster(
        image_status, image_text, muse_image_status, muse_image_text
    )
    image_prices = parse_image_prices(pricing_text)
    capability_subject = next(iter(parse_image_model_ids(image_text)), None)
    for model_id in image_ids:
        models.append(
            image_row(
                model_id,
                image_capability if model_id == capability_subject else None,
                image_prices.get(model_id),
                retired=_image_retired(
                    model_id, pricing_text, image_text, muse_image_text
                ),
            )
        )

    apply_context_window_overrides(models)
    for row in models:
        tool_search = meta_tool_search_support(row, tool_search_documented)
        if tool_search is not None:
            row["supports_tool_search"] = tool_search
            # The detail profile is master data in llmcapa._masters,
            # attached at load time; records carry only the flag.
            row.pop("tool_search", None)
    retired_unlisted: list[str] = []
    if DATA.exists():
        existing_models = json.loads(DATA.read_text(encoding="utf-8"))["models"]
        retired_unlisted = retire_unlisted_records(models, existing_models)
    meta = {
        "home_status": home_status,
        "models_status": models_status,
        "pricing_status": pricing_status,
        "image_status": image_status,
        "image_capability": image_capability,
        "muse_image_status": muse_image_status,
        "voice_entries": len(voice_entries),
        "image_entries": len(image_ids),
        "table_entries": len(table),
        "product_entries": len(product),
        "tool_calling_status": tool_calling_status,
        "tool_search_documented": tool_search_documented,
        "glimmer_text_len": len(glimmer_text),
        "glimmer_versions": len(glimmer_versions),
        "retired_unlisted": retired_unlisted,
        "home_has_spark_13": "Muse Spark 1.3" in home_text,
    }
    return models, meta


def main() -> int:
    models, _meta = build()
    models.sort(key=lambda m: m.get("model_id", ""))
    DATA.write_text(
        json.dumps({"models": models}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    active = sum(1 for m in models if not m.get("deprecated"))
    priced = sum(
        1 for m in models if (m.get("pricing") or {}).get("input_per_1m") is not None
    )

    print(
        f"meta.json: {len(models)} models (active={active}, token-priced={priced})",
        flush=True,
    )
    for m in models:
        p = m.get("pricing") or {}
        print(
            f"  {m['model_id']:32} ctx={m['context_window']} "
            f"price={p.get('input_per_1m')}/{p.get('output_per_1m')}",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    code = main()
    from _image_capability_postprocess import apply

    apply(providers={"meta"})
    raise SystemExit(code)
