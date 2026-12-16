"""Refresh Particle Inference API models from Particle's official docs."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from scripts.provider_updates._catalog_io import load_json, save_json
    from scripts.provider_updates._http import fetch_text
except ModuleNotFoundError:  # Running this updater directly by path.
    from _catalog_io import load_json, save_json
    from _http import fetch_text

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "src" / "llmcapa" / "data" / "particle-ai.json"
MODELS_SOURCE = "https://docs.particle.ai/models"
MODELS_URL = MODELS_SOURCE + ".md"
PRICING_SOURCE = "https://particle.ai/pricing"
# The public pricing page loads its current standard rates from this official
# JSON endpoint. The values are dynamic, unlike the usage-billing guide.
PRICING_URL = "https://platform.particle.ai/api/pricing?scope=public"
BASE_URL = "https://api.particle.ai/v1"
RESPONSES_URL = "wss://api.particle.ai/v1/responses"

# These are the production entries in Particle's official model catalog.
# This catalog is scoped to the Particle Inference API, so it may contain
# models also offered by their original labs or other inference services.
MODEL_SPECS: tuple[dict[str, Any], ...] = (
    {
        "model_id": "particle-ai/particle-1",
        "pricing_id": "particle-1",
        "display_name": "Particle-1",
        "aliases": ["particle-1"],
        "reasoning_effort_values": [
            "none",
            "minimal",
            "low",
            "medium",
            "high",
            "xhigh",
            "max",
            "ultra",
        ],
        "reasoning_can_be_disabled": True,
        "tool_calling_status": "qualified",
        "off_peak_factor": 0.5,
    },
    {
        "model_id": "deepseek-ai/deepseek-v41-flash-1017",
        "pricing_id": "deepseek-v41-flash-1017",
        "display_name": "DeepSeek V4.1 Flash",
        "aliases": [
            "deepseek-v41-flash-1017",
            "deepseek-v4.1-flash",
            "deepseek-v4-flash-0731",
            "deepseek-v4-flash",
            "deepseek-v4.1-flash-1017",
        ],
        "reasoning_effort_values": [
            "none",
            "minimal",
            "low",
            "medium",
            "high",
            "xhigh",
            "max",
            "ultra",
        ],
        "reasoning_can_be_disabled": True,
        "tool_calling_status": "qualified",
        "off_peak_factor": 0.5,
    },
    {
        "model_id": "glm-5.3-flash",
        "pricing_id": "glm-5.3-flash",
        "display_name": "GLM 5.3 Flash",
        "aliases": ["glm5.3flash"],
        "reasoning_effort_values": ["minimal", "low", "medium", "high", "xhigh", "max"],
        "reasoning_can_be_disabled": False,
        "tool_calling_status": "supported",
        "off_peak_factor": 0.5,
    },
    {
        "model_id": "moonshotai/kimi-k3.1-pro",
        "pricing_id": "kimi-k3.1-pro",
        "display_name": "Kimi K3.1 Pro",
        "aliases": ["kimi-k3.1-pro"],
        "reasoning_effort_values": [
            "none",
            "minimal",
            "low",
            "medium",
            "high",
            "xhigh",
            "max",
            "ultra",
        ],
        "reasoning_can_be_disabled": True,
        "tool_calling_status": "supported",
        "off_peak_factor": 0.5,
    },
)


def _table_cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def parse_prices(markdown: str) -> dict[str, dict[str, float]]:
    """Parse official standard rates from live JSON or legacy Markdown."""
    accepted = {str(spec["pricing_id"]) for spec in MODEL_SPECS}
    result: dict[str, dict[str, float]] = {}
    try:
        payload = json.loads(markdown)
    except json.JSONDecodeError:
        payload = None
    if payload is not None:
        if not isinstance(payload, dict) or not isinstance(payload.get("prices"), list):
            raise ValueError(
                "Particle public pricing endpoint returned an invalid payload"
            )
        for row in payload["prices"]:
            if not isinstance(row, dict) or row.get("period") != "standard":
                continue
            model_id = str(row.get("model") or "")
            if model_id not in accepted:
                continue
            fields = {
                "input_per_1m": row.get("inputUsdPerMillion"),
                "cached_input_per_1m": row.get("cachedInputUsdPerMillion"),
                "output_per_1m": row.get("outputUsdPerMillion"),
            }
            if any(
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or value < 0
                for value in fields.values()
            ):
                raise ValueError(f"Particle pricing row is invalid for {model_id}")
            result[model_id] = {key: float(value) for key, value in fields.items()}
        missing = accepted - result.keys()
        if missing:
            raise ValueError(
                "Particle public pricing endpoint is missing models: "
                f"{sorted(missing)}"
            )
        return result

    for line in markdown.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = _table_cells(line)
        if not cells:
            continue
        model_id = cells[0].strip("`")
        if model_id not in accepted:
            continue
        prices = []
        for cell in cells[1:]:
            match = re.search(r"\\?\$\s*([\d,]+(?:\.\d+)?)", cell)
            if match:
                prices.append(float(match.group(1).replace(",", "")))
        if len(prices) < 3:
            raise ValueError(f"Particle pricing row is incomplete for {model_id}")
        result[model_id] = {
            "input_per_1m": prices[0],
            "cached_input_per_1m": prices[1],
            "output_per_1m": prices[2],
        }
    missing = accepted - result.keys()
    if missing:
        raise ValueError(f"Particle pricing docs are missing models: {sorted(missing)}")
    return result


def _model_doc_section(markdown: str, spec: dict[str, Any]) -> str:
    """Return the official docs section containing this model's public ID.

    Particle's model docs use human-readable headings (for example,
    ``DeepSeek V4.1 Flash 1017``) rather than the API pricing ID. Prefer the
    exact public ID within a section; retain the old exact-heading fallback
    for older docs snapshots.
    """
    heading = str(spec["pricing_id"])
    model_id = str(spec["model_id"])
    headings = list(re.finditer(r"(?m)^##[ \t]+([^\r\n]+?)[ \t]*$", markdown))
    for index, match in enumerate(headings):
        end = (
            headings[index + 1].start() if index + 1 < len(headings) else len(markdown)
        )
        section = markdown[match.end() : end]
        if model_id in section:
            return section
        if match.group(1).strip().casefold() == heading.casefold():
            raise ValueError(f"Particle model docs are missing public ID {model_id}")
    raise ValueError(f"Particle model docs are missing section {heading}")


def _published_token_limit(section: str, label: str, model_id: str) -> int:
    """Read a token limit from either a Markdown table row or a label line."""
    value = None
    for line in section.splitlines():
        stripped = line.strip()
        if stripped.startswith("|"):
            cells = [cell.strip().strip("`") for cell in stripped.strip("|").split("|")]
            if len(cells) >= 2 and cells[0].casefold() == label.casefold():
                value = cells[1]
                break
        match = re.match(rf"{re.escape(label)}\s*:\s*(.+)$", stripped, re.IGNORECASE)
        if match:
            value = match.group(1)
            break
    if value is None:
        raise ValueError(f"Particle docs do not publish {label} for {model_id}")
    clamped = re.search(r"\bclamped to\s+([\d,]+)", value, re.IGNORECASE)
    if clamped:
        return int(clamped.group(1).replace(",", ""))
    numbers = re.findall(r"\d[\d,]*", value)
    if not numbers:
        raise ValueError(f"Particle docs have an invalid {label} for {model_id}")
    # Some docs describe a clamp threshold and its resulting ceiling; the last
    # number is the published maximum. For a plain number this is the only one.
    return int(numbers[-1].replace(",", ""))


def parse_inventory(
    models_markdown: str,
    pricing_markdown: str,
    *,
    checked_at: str | None = None,
) -> list[dict[str, Any]]:
    """Combine the official model catalog and billing table into records."""
    prices = parse_prices(pricing_markdown)
    checked_at = checked_at or datetime.now(timezone.utc).date().isoformat()

    records = []
    for spec in MODEL_SPECS:
        price = prices[str(spec["pricing_id"])]
        section = _model_doc_section(models_markdown, spec)
        context_window = _published_token_limit(
            section, "Context window", str(spec["model_id"])
        )
        max_output_tokens = _published_token_limit(
            section, "Output ceiling", str(spec["model_id"])
        )
        off_peak_factor = float(spec["off_peak_factor"])
        model_id = str(spec["model_id"])
        records.append(
            {
                "provider": "particle-ai",
                "model_id": model_id,
                "display_name": str(spec["display_name"]),
                "context_window": context_window,
                "max_output_tokens": max_output_tokens,
                "input_modalities": ["text", "image"],
                "output_modalities": ["text"],
                "supports_function_calling": True,
                "supports_json_mode": True,
                "supports_json_schema": False,
                "supports_streaming": True,
                "supports_vision": True,
                "supports_reasoning": True,
                "supports_chat_completion": True,
                "supports_responses_api": True,
                "supports_reasoning_effort": True,
                "reasoning_effort_values": list(spec["reasoning_effort_values"]),
                "supports_thinking_budget": False,
                "deprecated": False,
                "aliases": list(spec["aliases"]),
                "license_type": "api",
                "pricing": {
                    "input_per_1m": price["input_per_1m"],
                    "output_per_1m": price["output_per_1m"],
                    "currency": "USD",
                },
                "extra": {
                    "source": MODELS_SOURCE,
                    "pricing_source": PRICING_SOURCE,
                    "official_source_checked_at": checked_at,
                    "base_url": BASE_URL,
                    "responses_websocket_url": RESPONSES_URL,
                    "auth": "bearer",
                    "protocol": "openai-compatible",
                    "default_output_tokens": 32_000,
                    "cached_input_per_1m": price["cached_input_per_1m"],
                    "off_peak_pricing": {
                        "input_per_1m": price["input_per_1m"] * off_peak_factor,
                        "cached_input_per_1m": price["cached_input_per_1m"]
                        * off_peak_factor,
                        "output_per_1m": price["output_per_1m"] * off_peak_factor,
                        "currency": "USD",
                    },
                    "off_peak_period": "20:30-04:00 America/New_York",
                    "reasoning_default_effort": "high",
                    "reasoning_can_be_disabled": spec["reasoning_can_be_disabled"],
                    "tool_calling_status": spec["tool_calling_status"],
                    "structured_outputs_status": "json_schema_best_effort_no_guarantee",
                    "prompt_and_completion_share_context": True,
                    "not_listed_in_current_docs": False,
                },
            }
        )
    return records


def merge_inventory(
    current: list[dict[str, Any]],
    previous: list[dict[str, Any]],
    *,
    checked_at: str,
) -> list[dict[str, Any]]:
    old_by_id = {
        str(row.get("model_id", "")).casefold(): row
        for row in previous
        if isinstance(row, dict) and row.get("model_id")
    }
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for fresh in current:
        model_id = str(fresh["model_id"])
        key = model_id.casefold()
        row = dict(old_by_id.get(key) or {})
        row.update(fresh)
        extra = dict(old_by_id.get(key, {}).get("extra") or {})
        extra.update(fresh.get("extra") or {})
        extra["official_source_checked_at"] = checked_at
        row["extra"] = extra
        merged.append(row)
        seen.add(key)
    for old in previous:
        if not isinstance(old, dict):
            continue
        key = str(old.get("model_id", "")).casefold()
        if key and key not in seen:
            row = dict(old)
            extra = dict(row.get("extra") or {})
            extra.update(
                {
                    "official_source_checked_at": checked_at,
                    "not_listed_in_current_docs": True,
                }
            )
            row["extra"] = extra
            merged.append(row)
    return merged


def update_catalog(
    models_markdown: str | None = None,
    pricing_markdown: str | None = None,
    *,
    checked_at: str | None = None,
) -> list[dict[str, Any]]:
    """Refresh the Particle provider catalog using only its official docs."""
    if models_markdown is None:
        models_markdown = fetch_text(
            MODELS_URL,
            headers={
                "Accept": "text/markdown,text/plain,*/*",
                "User-Agent": "llmcapa-provider-updater/1.0",
            },
            timeout=30,
            max_bytes=2_000_000,
        )
    if pricing_markdown is None:
        pricing_markdown = fetch_text(
            PRICING_URL,
            headers={
                "Accept": "text/markdown,text/plain,*/*",
                "User-Agent": "llmcapa-provider-updater/1.0",
            },
            timeout=30,
            max_bytes=2_000_000,
        )
    checked_at = checked_at or datetime.now(timezone.utc).date().isoformat()
    current = parse_inventory(models_markdown, pricing_markdown, checked_at=checked_at)
    data = load_json(DATA) if DATA.exists() else {"models": []}
    merged = merge_inventory(current, data.get("models") or [], checked_at=checked_at)
    save_json(DATA, {**data, "models": merged})
    print(
        f"particle-ai.json: refreshed {len(current)} official models; total={len(merged)}"
    )
    return merged


def main() -> None:
    update_catalog()


if __name__ == "__main__":
    main()
