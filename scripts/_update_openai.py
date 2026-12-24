"""Update the OpenAI catalog from the official model and pricing documentation.

This updater deliberately does not maintain a hard-coded model list.  The
official models index is the source of truth; existing records are retained
only when a model is not present in the current index (legacy compatibility).
"""

from __future__ import annotations

import json
import re
import ssl
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

from _image_capability_postprocess import (
    minimal_image_capability,
    parse_image_input_constraints,
)

try:
    from _profile_refs import resolve_profile_ref
except ImportError:  # package-style test imports
    from scripts._profile_refs import resolve_profile_ref

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src" / "llmcapa" / "data" / "openai.json"
# The /models/all page is the official complete catalog.  We use its
# documented Markdown representation so the model links can be parsed without
# browser rendering, then fetch each linked model page for model-specific
# reasoning.effort values.
MODELS_URL = "https://developers.openai.com/api/docs/models/all.md"
PRICING_URL = "https://developers.openai.com/api/docs/pricing.md"
# The pricing page defines the wide-table tiers as "Short context:
# <=272K input tokens. Long context: >272K input tokens."
LONG_CONTEXT_THRESHOLD_TOKENS = 272_000
BASE = "https://developers.openai.com"
_INHERITABLE_CAPABILITY_FIELDS = (
    "context_window",
    "max_output_tokens",
    "input_modalities",
    "output_modalities",
    "supports_chat_completion",
    "supports_responses_api",
    "supports_streaming",
    "supports_function_calling",
    "supports_json_mode",
    "supports_json_schema",
    "supports_vision",
    "supports_reasoning",
    "supports_reasoning_effort",
    "supports_reasoning_mode",
    "supports_thinking_budget",
    "supports_thinking_level",
    "supports_fim",
    "supports_anthropic_api",
    "supports_google_api",
    "supports_realtime",
    "supports_tool_search",
    "supports_server_compaction",
    "supports_prompt_cache",
    "supports_invoke",
    "supports_interactions_api",
    "reasoning_effort_values",
    "reasoning_mode_values",
    "thinking_budget_values",
    "thinking_level_values",
    "server_compaction_forms",
    "image",
    "audio",
    "video",
    "document",
    "embedding",
    "rerank",
    "spatial",
    "decision",
    "computer_use",
    "responses_api",
    "tool_search",
    "prompt_cache",
    "invoke_format",
    "reasoning_detail",
    "api_surfaces",
)
SPECIALIZED_SOURCE = PRICING_URL.removesuffix(".md")
ENDPOINT = {
    "base_url": "https://api.openai.com/v1",
    "protocol": "openai-compatible",
    "auth": "bearer",
    "source": "https://platform.openai.com/docs/api-reference",
}


def fetch(url: str) -> str:
    req = Request(url, headers={"User-Agent": "llmcapa-openai-updater/1.0"})
    with urlopen(req, timeout=30, context=ssl.create_default_context()) as r:
        return r.read().decode("utf-8")


def number(text: str, default: int = 0) -> int:
    m = re.search(r"[\d,]+", text)
    return int(m.group(0).replace(",", "")) if m else default


def parse_reasoning_effort_values(text: str) -> list[str]:
    """Extract the documented reasoning.effort enum from a model page."""
    effort = re.search(r"Reasoning\.effort supports:?\s*([^.]+)", text, re.IGNORECASE)
    if not effort:
        return []
    values = re.split(r"\s*,\s*|\s+and\s+", effort.group(1).strip())
    cleaned = []
    for value in values:
        value = re.sub(r"\s*\(default\)", "", value, flags=re.IGNORECASE)
        value = re.sub(r"^and\s+", "", value.strip(), flags=re.IGNORECASE)
        value = value.strip().strip("`'\"").strip().rstrip(".").lower()
        if value:
            cleaned.append(value)
    return cleaned


def parse_supported_tools(text: str) -> set[str] | None:
    """Parse a model page's Responses API supported-tools list if present."""
    section = re.search(
        r"^##\s+Supported tools\s*$\n(.*?)(?=^##\s|\Z)",
        text,
        re.IGNORECASE | re.MULTILINE | re.DOTALL,
    )
    if not section:
        return None
    return set(
        re.findall(
            r"^-\s+`?([a-z][a-z0-9_]*)`?\s*$",
            section.group(1),
            re.IGNORECASE | re.MULTILINE,
        )
    )


def parse_computer_use_capability(
    model_id: str, path: str, supported_tools: set[str] | None
) -> dict | None:
    """Build normalized Computer Use metadata when OpenAI documents the tool.

    The model pages' supported-tools list is authoritative for whether a model
    can use Computer Use through the Responses API. The list does not document
    the individual action schema or supported environments, so leave those
    optional fields unset rather than inferring them from the legacy preview.
    """
    if supported_tools is None or "computer_use" not in supported_tools:
        return None
    return {
        "supported": True,
        "native": True,
        "provider": "openai",
        "model": model_id,
        "api_type": "responses",
        "tool_type": "computer_use",
        "status": "documented",
        "source_url": BASE + path.removesuffix(".md"),
        "checked_at": datetime.now(timezone.utc).date().isoformat(),
    }


def parse_reasoning_mode_values(
    model_id: str, supports_responses_api: bool
) -> list[str]:
    """Return modes documented by OpenAI's GPT-5.6/GPT-6 reasoning guide."""
    if supports_responses_api and re.match(r"^gpt-(?:5\.6|6)(?:-|$)", model_id.lower()):
        return ["standard", "pro"]
    return []


def detail(path: str) -> dict:
    text = fetch(BASE + path)
    model = re.search(r"Model ID:\s*`([^`]+)`", text)
    if not model:
        return {}
    mid = model.group(1)

    def line(pattern: str, default: int = 0) -> int:
        m = re.search(pattern, text, re.IGNORECASE)
        return number(m.group(1), default) if m else default

    inp = re.search(r"Input modalities:\s*([^\n]+)", text, re.IGNORECASE)
    out = re.search(r"Output modalities:\s*([^\n]+)", text, re.IGNORECASE)
    input_modalities = (
        [x.strip().lower() for x in re.split(r"[,/]", inp.group(1))]
        if inp
        else ["text"]
    )
    output_modalities = (
        [x.strip().lower() for x in re.split(r"[,/]", out.group(1))]
        if out
        else ["text"]
    )
    features = set(re.findall(r"^- ([a-z_]+)\s*$", text, re.IGNORECASE | re.MULTILINE))
    # The model pages list "file_uploads" as a supported feature but do
    # not repeat it in the Input modalities line. The official File
    # inputs guide (https://platform.openai.com/docs/guides/pdf-files)
    # documents file input for these models, so record it as the "file"
    # input modality; the detailed limits live in the document profile.
    if "file_uploads" in features and "file" not in input_modalities:
        input_modalities.append("file")

    def supported(name: str) -> bool:
        m = re.search(
            rf"\|\s*{re.escape(name)}[^|]*\|\s*[^|]*\|\s*(Supported|Not supported)",
            text,
            re.IGNORECASE,
        )
        return bool(m and m.group(1).lower() == "supported")

    snapshot_section = text.split("## Snapshots", 1)
    aliases = (
        re.findall(
            r"^- `([^`]+)`(?:\s+[—–-]\s+.*)?$",
            snapshot_section[1],
            re.MULTILINE,
        )
        if len(snapshot_section) == 2
        else []
    )
    aliases.extend(
        re.findall(r"`([^`]+)`\s+alias routes requests to", text, re.IGNORECASE)
    )
    aliases = list(dict.fromkeys(aliases))
    extra = {"source": BASE + path, "endpoints": [ENDPOINT]}
    default = re.search(r"Default snapshot:\s*`([^`]+)`", text, re.IGNORECASE)
    if default:
        extra["default_snapshot"] = default.group(1)
    if (
        "requires separate approval" in text.lower()
        or "required approval" in text.lower()
    ):
        extra["required_approval"] = True
    entry = {
        "provider": "openai",
        "model_id": mid,
        "display_name": (
            re.search(r"^#\s+(.+)$", text, re.MULTILINE).group(1).strip()
            if re.search(r"^#\s+(.+)$", text, re.MULTILINE)
            else mid
        ),
        "context_window": line(r"([\d,]+) context window"),
        "max_output_tokens": line(r"([\d,]+) max output tokens"),
        "input_modalities": input_modalities,
        "output_modalities": output_modalities,
        "deprecated": bool(
            re.search(r"(?im)^Status:\s*(?:Deprecated|Shut down|Retired)\b", text)
        )
        or (
            not re.search(r"(?im)^Status:", text)
            and "deprecated" in text[:1000].lower()
        ),
        "aliases": aliases,
        "extra": extra,
    }
    entry["supports_vision"] = "image" in input_modalities
    entry["supports_function_calling"] = "function_calling" in features
    entry["supports_json_mode"] = "structured_outputs" in features
    entry["supports_streaming"] = "streaming" in features
    entry["supports_responses_api"] = supported("Responses")
    entry["supports_chat_completion"] = supported("Chat Completions")
    supported_tools = parse_supported_tools(text)
    if supported_tools is not None:
        entry["supports_tool_search"] = bool(
            entry["supports_responses_api"] and "tool_search" in supported_tools
        )
    computer_use = parse_computer_use_capability(mid, path, supported_tools)
    if computer_use is not None:
        entry["computer_use"] = computer_use
    entry["supports_reasoning"] = (
        "reasoning token support" in text.lower() or "reasoning" in features
    )
    mode_values = parse_reasoning_mode_values(mid, entry["supports_responses_api"])
    if mode_values:
        entry["supports_reasoning_mode"] = True
        entry["reasoning_mode_values"] = mode_values
    effort_values = parse_reasoning_effort_values(text)
    if effort_values:
        entry["reasoning_effort_values"] = effort_values
    # No fallback values: the o-series model pages do not state the enum
    # and no official source lists it per model, so models whose page does
    # not document values stay unset instead of receiving guessed levels.
    # Keep the boolean capability flag in sync with the discovered values.
    # Previously values were written without setting this flag, causing
    # reasoning-capable OpenAI models (for example gpt-6-astra) to report
    # supports("reasoning_effort") == False.
    entry["supports_reasoning_effort"] = bool(entry.get("reasoning_effort_values"))
    image = minimal_image_capability(entry)
    image_constraints = parse_image_input_constraints(text)
    if image is not None or image_constraints:
        image = image or {}
        image.update(image_constraints)
        image["source_url"] = BASE + path
        image["status"] = "documented"
        entry["image"] = image
    cutoff = re.search(r"([A-Z][a-z]{2} \d{1,2}, \d{4}) knowledge cutoff", text)
    if cutoff:
        entry["knowledge_cutoff"] = cutoff.group(1)
    return entry


def parse_pricing_table(markdown: str) -> dict[str, dict[str, float]]:
    """Read named price columns rather than guessing their position.

    The official table can list Input, Cached input, and Output in different
    orders. Missing/unparseable rates must never be guessed.
    """
    result: dict[str, dict[str, float]] = {}
    header: dict[str, int] = {}

    for line in markdown.splitlines():
        stripped = line.strip()
        if not (stripped.startswith("|") and stripped.endswith("|")):
            if stripped:
                header = {}
            continue
        columns = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(columns) < 3:
            continue

        if columns[0].strip("` ").casefold() in ("model", "model id"):
            normalized = [
                re.sub(r"[^a-z ]", " ", value.lower()).strip() for value in columns
            ]
            header = {}
            for index, value in enumerate(normalized):
                if "long" in value and "cached" in value and "input" in value:
                    key = "long_cached_input_per_1m"
                elif "long" in value and "input" in value:
                    key = "long_input_per_1m"
                elif "long" in value and "output" in value:
                    key = "long_output_per_1m"
                elif "cached" in value and "input" in value:
                    key = "cached_input_per_1m"
                elif "input" in value:
                    key = "input_per_1m"
                elif "output" in value:
                    key = "output_per_1m"
                else:
                    continue
                # A repeated column group must not replace the first
                # (short-context) mapping already recorded for a slot.
                header.setdefault(key, index)
            header["columns"] = len(columns)
            continue
        if not all(key in header for key in ("input_per_1m", "output_per_1m")):
            continue
        if len(columns) != header["columns"]:
            continue

        def rate_at(row: list[str], index: int) -> float | None:
            value = row[index].strip().replace(",", "")
            match = re.match(r"^\$?\s*(\d+(?:\.\d+)?)", value)
            return float(match.group(1)) if match else None

        input_rate = rate_at(columns, header["input_per_1m"])
        output_rate = rate_at(columns, header["output_per_1m"])
        if input_rate is None or output_rate is None:
            continue

        # Rows may carry an annotation such as "(<272K context length)";
        # the catalog id is the bare model name.
        name = re.sub(r"\s*\([^)]*\)\s*$", "", columns[0].strip("` "))
        rates = {"input_per_1m": input_rate, "output_per_1m": output_rate}
        if "cached_input_per_1m" in header:
            cached_rate = rate_at(columns, header["cached_input_per_1m"])
            if cached_rate is not None:
                rates["cached_input_per_1m"] = cached_rate
        for key in (
            "long_input_per_1m",
            "long_output_per_1m",
            "long_cached_input_per_1m",
        ):
            if key in header:
                long_rate = rate_at(columns, header[key])
                if long_rate is not None:
                    rates[key] = long_rate
        result[name] = rates
    return result


def standard_pricing_section(markdown: str) -> str:
    """Return the Standard pricing section of the official pricing page.

    The page also publishes Fast and Ultrafast tables listing the same
    models at premium rates; headline catalog prices are the Standard
    ones.  Pages without the tier headings fall back to everything
    before the Batch section, as before.
    """
    if "### Standard pricing data" in markdown:
        return markdown.split("### Standard pricing data", 1)[1].split(
            "### Fast pricing data", 1
        )[0]
    return markdown.split("### Batch pricing data", 1)[0]


def prices(markdown: str) -> dict[str, tuple[float, float]]:
    return {
        name: (rates["input_per_1m"], rates["output_per_1m"])
        for name, rates in parse_pricing_table(markdown).items()
    }


def _plain_cell(cell: str) -> str:
    """Strip HTML anchors/tags and markdown links from a table cell."""
    text = re.sub(r"<[^>]+>", "", cell)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return " ".join(text.split())


def parse_specialized_models(markdown: str) -> list[dict]:
    """Parse the Specialized models grouped pricing table (Standard tab).

    These models have no pages in the all-models index; the pricing page
    is their only official listing.  Rows are grouped by category and
    carry separate short/long context rates.  Only the Standard table is
    read: the section is cut at the Fast tab, like the main tables.
    """
    section_match = re.search(
        r"(?ims)^Specialized models[ \t]*\r?\n(.*?)(?=^<a id=\"built-in-tools\"|\Z)",
        markdown,
    )
    if not section_match:
        return []

    section = section_match.group(1)
    # The Fast tab repeats the table at premium rates; Standard only.
    section = re.split(r"(?m)^Fast[ \t]*\r?$", section, maxsplit=1)[0]

    def rate_at(row: list[str], index: int) -> float | None:
        value = row[index].strip().replace(",", "")
        match = re.match(r"^\$?\s*(\d+(?:\.\d+)?)", value)
        return float(match.group(1)) if match else None

    models: dict[str, dict] = {}
    header: dict[str, int] = {}
    columns_count = 0
    for line in section.splitlines():
        stripped = line.strip()
        if not (stripped.startswith("|") and stripped.endswith("|")):
            if stripped:
                header = {}
            continue
        columns = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(columns) < 3:
            continue
        if _plain_cell(columns[0]).casefold() == "category":
            normalized = [
                re.sub(r"[^a-z ]", " ", _plain_cell(value).lower()).strip()
                for value in columns
            ]
            header = {}
            for index, value in enumerate(normalized):
                if value == "model":
                    header["model"] = index
                elif "cached" in value and "input" in value:
                    header.setdefault("cached_input_per_1m", index)
                elif "input" in value:
                    header.setdefault("input_per_1m", index)
                elif "output" in value:
                    header.setdefault("output_per_1m", index)
            columns_count = len(columns)
            continue
        if not all(key in header for key in ("model", "input_per_1m", "output_per_1m")):
            continue
        if len(columns) != columns_count:
            continue

        model_cell = _plain_cell(columns[header["model"]])
        tier_match = re.match(r"^(.*?)\s*\((short|long) context\)\s*$", model_cell)
        if tier_match:
            model_id, tier = tier_match.group(1), tier_match.group(2)
        else:
            model_id, tier = model_cell, "short"
        model_id = model_id.strip("` ")
        input_rate = rate_at(columns, header["input_per_1m"])
        output_rate = rate_at(columns, header["output_per_1m"])
        if not model_id or input_rate is None or output_rate is None:
            continue
        category_cell = columns[0]
        category = _plain_cell(category_cell)
        link = re.search(r"\]\((https?://[^)]+)\)", category_cell)
        entry = models.setdefault(
            model_id,
            {
                "model_id": model_id,
                "category": category,
                "required_approval": "trusted access" in category.casefold(),
                "access_program_url": link.group(1) if link else None,
            },
        )
        prefix = "" if tier == "short" else "long_"
        entry[f"{prefix}input_per_1m"] = input_rate
        entry[f"{prefix}output_per_1m"] = output_rate
        if "cached_input_per_1m" in header:
            cached_rate = rate_at(columns, header["cached_input_per_1m"])
            if cached_rate is not None:
                entry[f"{prefix}cached_input_per_1m"] = cached_rate
    return [
        model
        for model in models.values()
        if "input_per_1m" in model and "output_per_1m" in model
    ]


def _specialized_display_name(model_id: str) -> str:
    """Derive a display name from the model id, as the page names them."""
    if model_id.startswith("gpt-rosalind-"):
        return (
            "GPT-Rosalind "
            + model_id.removeprefix("gpt-rosalind-").replace("-", " ").title()
        )
    if model_id.endswith("-rosalind"):
        return (
            "GPT-"
            + model_id.removesuffix("-rosalind").removeprefix("gpt-")
            + " Rosalind"
        )
    name = model_id
    suffix = ""
    if name.endswith("-law"):
        name, suffix = name[: -len("-law")], " for Law"
    tokens = name.split("-")
    head = "GPT-" + tokens[1] if len(tokens) > 1 else "GPT"
    tail = " ".join("API" if token == "api" else token.title() for token in tokens[2:])
    return head + (f" {tail}" if tail else "") + suffix


def _specialized_base_model(
    model_id: str, base_models: dict[str, dict] | None
) -> tuple[str, dict] | None:
    """Find the longest known non-specialized model-id prefix, if any."""
    if not base_models:
        return None
    candidates = []
    for base_id, record in base_models.items():
        if not isinstance(base_id, str) or not model_id.startswith(base_id + "-"):
            continue
        if record.get("provider", "openai") != "openai":
            continue
        if (record.get("extra") or {}).get("spec_status") == "pricing_only":
            continue
        candidates.append((base_id, record))
    return max(candidates, key=lambda item: len(item[0]), default=None)


def _is_unknown_capability_value(field: str, value, *, legacy_text_default: bool) -> bool:
    if value is None:
        return True
    if isinstance(value, (list, dict)) and not value:
        return True
    if field in {"context_window", "max_output_tokens"} and value == 0:
        return True
    return legacy_text_default and field in {
        "input_modalities",
        "output_modalities",
    } and value == ["text"]


def specialized_catalog_entry(
    model: dict,
    previous: dict | None = None,
    base_models: dict[str, dict] | None = None,
) -> dict:
    """Create/update a pricing-only record, inheriting unknown capabilities from a known base.

    Only a strict model-id prefix is considered a parent (for example,
    ``gpt-6.3-astra-law`` derives from ``gpt-6.3-astra``). Pricing and
    model-specific metadata are never inherited.
    """
    pricing = {
        "input_per_1m": model["input_per_1m"],
        "output_per_1m": model["output_per_1m"],
        "currency": "USD",
    }
    if "long_input_per_1m" in model and "long_output_per_1m" in model:
        pricing["long_input_per_1m"] = model["long_input_per_1m"]
        pricing["long_output_per_1m"] = model["long_output_per_1m"]
        pricing["prompt_length_threshold_tokens"] = LONG_CONTEXT_THRESHOLD_TOKENS
    entry = dict(previous or {})
    entry.update(
        {
            "provider": "openai",
            "model_id": model["model_id"],
            "display_name": _specialized_display_name(model["model_id"]),
            "context_window": entry.get("context_window", 0),
            "max_output_tokens": entry.get("max_output_tokens", 0),
            "input_modalities": entry.get("input_modalities", ["text"]),
            "output_modalities": entry.get("output_modalities", ["text"]),
            "deprecated": entry.get("deprecated", False),
            "aliases": entry.get("aliases", []),
            "pricing": pricing,
        }
    )
    # Pricing is documented, but a separate model page does not document these
    # API features. Keep them unknown instead of inheriting dataclass defaults.
    for field in (
        "supports_chat_completion",
        "supports_responses_api",
        "supports_streaming",
        "supports_function_calling",
        "supports_json_mode",
        "supports_vision",
        "supports_reasoning",
        "supports_reasoning_effort",
        "supports_thinking_budget",
        "supports_thinking_level",
        "supports_fim",
        "supports_anthropic_api",
        "supports_google_api",
        "supports_realtime",
    ):
        entry.setdefault(field, None)
    extra = dict(entry.get("extra") or {})
    extra.update(
        {
            "source": SPECIALIZED_SOURCE,
            "spec_status": "pricing_only",
            "category": model["category"],
        }
    )
    if "cached_input_per_1m" in model:
        extra["cached_input_per_1m"] = model["cached_input_per_1m"]
    if "long_cached_input_per_1m" in model:
        extra["long_cached_input_per_1m"] = model["long_cached_input_per_1m"]
    if model["required_approval"]:
        extra["required_approval"] = True
    if model["access_program_url"]:
        extra["access_program_url"] = model["access_program_url"]

    base_match = _specialized_base_model(model["model_id"], base_models)
    if base_match is not None:
        base_id, base = base_match
        old_inheritance = extra.get("capability_inheritance") or {}
        previously_inherited = set(old_inheritance.get("fields") or [])
        legacy_text_default = (
            extra.get("spec_status") == "pricing_only"
            and not previously_inherited
        )
        inherited_fields = []
        for field in _INHERITABLE_CAPABILITY_FIELDS:
            current_value = entry.get(field)
            was_inherited = field in previously_inherited
            if not was_inherited and not _is_unknown_capability_value(
                field, current_value, legacy_text_default=legacy_text_default
            ):
                continue
            base_value = base.get(field)
            if base_value is None or base_value == [] or base_value == {}:
                continue
            if field in {"context_window", "max_output_tokens"} and base_value == 0:
                continue
            entry[field] = deepcopy(base_value)
            if field == "computer_use" and isinstance(entry[field], dict):
                entry[field]["model"] = model["model_id"]
            inherited_fields.append(field)
        if inherited_fields:
            extra["capability_inheritance"] = {
                "base_model": base_id,
                "fields": inherited_fields,
            }
    entry["extra"] = extra
    return entry


def parse_model_index(index: str) -> tuple[list[str], set[str]]:
    """Return model-page paths and those explicitly marked Deprecated."""
    rows = re.findall(
        r"^- \[[^\]]+\]\((/api/docs/models/[^)]+\.md)\)(?::\s*([^\n]*))?",
        index,
        re.MULTILINE,
    )
    paths = [path for path, _ in rows]
    deprecated = {
        path
        for path, description in rows
        if re.match(r"\s*Deprecated\b", description or "", re.IGNORECASE)
    }
    return paths, deprecated


def preserve_curated_decision(old: dict, refreshed: dict) -> dict:
    """Keep endpoint-specific Decisions metadata across model-page refreshes."""
    if old.get("decision") is None:
        return refreshed
    if refreshed.get("decision") is None:
        refreshed["decision"] = old["decision"]
    if "decision" in old.get("output_modalities", []):
        modalities = refreshed.setdefault("output_modalities", [])
        if "decision" not in modalities:
            modalities.append("decision")
    return refreshed


def apply_server_compaction(models: list[dict]) -> None:
    """Mark server-side compaction from Responses API support.

    OpenAI documents compaction (the inline ``context_management``
    threshold form and the standalone ``/responses/compact`` endpoint)
    for the Responses API without scoping it per model, so the
    provider-level rule applies it to every Responses-capable model
    (owner decision, 2026-12-09).
    """
    for model in models:
        if model.get("supports_responses_api") is True:
            model["supports_server_compaction"] = True
            model["server_compaction_forms"] = ["threshold", "on_demand"]
        elif model.get("supports_server_compaction"):
            model["supports_server_compaction"] = False
            model.pop("server_compaction_forms", None)


def main() -> None:
    index = fetch(MODELS_URL)
    pricing_markdown = fetch(PRICING_URL)
    pricing = parse_pricing_table(standard_pricing_section(pricing_markdown))
    specialized_models = parse_specialized_models(pricing_markdown)
    for model in specialized_models:
        pricing.setdefault(
            model["model_id"],
            {
                key: model[key]
                for key in (
                    "input_per_1m",
                    "output_per_1m",
                    "cached_input_per_1m",
                    "long_input_per_1m",
                    "long_output_per_1m",
                    "long_cached_input_per_1m",
                )
                if key in model
            },
        )
    links, deprecated_paths = parse_model_index(index)
    current = json.loads(DATA.read_text(encoding="utf-8"))
    current_by_id = {m.get("model_id"): m for m in current.get("models", [])}
    updated, seen = [], set()
    for path in dict.fromkeys(links):
        try:
            entry = detail(path)
        except Exception as exc:  # noqa: BLE001
            print(f"skip {path}: {exc}")
            continue
        if not entry:
            continue
        mid = entry["model_id"]
        if path in deprecated_paths:
            entry["deprecated"] = True
        # Preserve library-specific metadata unless the official page replaces it.
        if mid in current_by_id:
            old = current_by_id[mid]
            merged = dict(old)
            merged.update(entry)
            merged["extra"] = {**old.get("extra", {}), **entry.get("extra", {})}
            # The model detail page is authoritative for fields it exposes,
            # but it does not always repeat the full image capability matrix.
            # Keep previously documented nested image constraints instead of
            # replacing them with the parser's minimal capability record.
            old_image = old.get("image")
            if type(old_image) is int:
                old_image = resolve_profile_ref("image", old_image)
            if old_image and entry.get("image"):
                merged["image"] = {**old_image, **entry["image"]}
                if old_image.get("endpoints") and entry["image"].get("endpoints"):
                    merged["image"]["endpoints"] = {
                        **old_image["endpoints"],
                        **entry["image"]["endpoints"],
                    }
            # Some official model pages omit the Reasoning.effort enum even
            # when the existing catalog has verified values. Do not replace
            # that metadata with the parser's default False; retain it unless
            # the page supplies a new non-empty enum.
            if not entry.get("reasoning_effort_values") and old.get(
                "reasoning_effort_values"
            ):
                merged["reasoning_effort_values"] = old["reasoning_effort_values"]
                merged["supports_reasoning_effort"] = True
            if (
                entry.get("supports_tool_search") is None
                and old.get("supports_tool_search") is not None
            ):
                merged["supports_tool_search"] = old["supports_tool_search"]
            if not entry.get("reasoning_mode_values") and old.get(
                "reasoning_mode_values"
            ):
                merged["reasoning_mode_values"] = old["reasoning_mode_values"]
                merged["supports_reasoning_mode"] = old.get(
                    "supports_reasoning_mode", True
                )
            merged = preserve_curated_decision(old, merged)
            entry = merged
        price_id = entry.get("extra", {}).get("default_snapshot", mid)
        rate = pricing.get(price_id) or pricing.get(mid)
        if rate:
            entry["pricing"] = {
                "input_per_1m": rate["input_per_1m"],
                "output_per_1m": rate["output_per_1m"],
                "currency": "USD",
            }
            if "cached_input_per_1m" in rate:
                entry.setdefault("extra", {})["cached_input_per_1m"] = rate[
                    "cached_input_per_1m"
                ]
            if "long_input_per_1m" in rate and "long_output_per_1m" in rate:
                entry["pricing"]["long_input_per_1m"] = rate["long_input_per_1m"]
                entry["pricing"]["long_output_per_1m"] = rate["long_output_per_1m"]
                entry["pricing"][
                    "prompt_length_threshold_tokens"
                ] = LONG_CONTEXT_THRESHOLD_TOKENS
            if "long_cached_input_per_1m" in rate:
                entry.setdefault("extra", {})["long_cached_input_per_1m"] = rate[
                    "long_cached_input_per_1m"
                ]
        else:
            # The pricing page may omit older models. Keep documented
            # historical rates instead of turning valid prices into null.
            entry.setdefault(
                "pricing",
                {"input_per_1m": None, "output_per_1m": None, "currency": "USD"},
            )
        updated.append(entry)
        seen.add(mid)
    pages_discovered = len(seen)
    updated_by_id = {entry.get("model_id"): i for i, entry in enumerate(updated)}
    base_models = {
        model.get("model_id"): model
        for model in current.get("models", [])
        if model.get("model_id")
        and (model.get("extra") or {}).get("spec_status") != "pricing_only"
    }
    base_models.update(
        {
            model.get("model_id"): model
            for model in updated
            if model.get("model_id")
            and (model.get("extra") or {}).get("spec_status") != "pricing_only"
        }
    )
    for model in specialized_models:
        mid = model["model_id"]
        if mid in updated_by_id:
            continue
        entry = specialized_catalog_entry(
            model, current_by_id.get(mid), base_models=base_models
        )
        updated_by_id[mid] = len(updated)
        updated.append(entry)
        seen.add(mid)
    for old in current.get("models", []):
        if old.get("model_id") not in seen:
            updated.append(old)
    apply_server_compaction(updated)
    updated.sort(key=lambda x: x.get("model_id", ""))
    payload = json.dumps({"models": updated}, ensure_ascii=False, indent=2) + "\n"
    DATA.write_bytes(payload.replace("\n", "\r\n").encode("utf-8"))
    print(
        f"openai.json: {len(updated)} models; discovered {pages_discovered} official "
        f"model pages and {len(specialized_models)} specialized pricing entries"
    )


if __name__ == "__main__":
    main()
