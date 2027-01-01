"""Build/refresh moonshot.json (Kimi) from the official platform.kimi.ai docs.

Everything in the catalog is derived from the live docs at refresh time:

- Roster, prices and per-series context windows: the pricing page
  https://platform.kimi.ai/docs/pricing/chat (the Markdown form carries
  the series context sentences; the price tables themselves only exist
  in the HTML page payload, so both forms are fetched).
- Current / deprecated placement and the deprecation notes kept on the
  K2 records: the model list https://platform.kimi.ai/docs/models.md
- Reasoning effort values: the thinking-models guide
  https://platform.kimi.ai/docs/guide/use-thinking-models.md
- Vision models: the vision guide
  https://platform.kimi.ai/docs/guide/use-kimi-vision-model.md

The K2 series models on the pricing table are listed as deprecated on
the model list (no new registrations; retirement planned for the end of
December 2026), but existing users can still call them, so they stay in
the catalog with the official note attached (owner decision, 2026-12-09).
Models that no longer appear on the pricing table (kimi-k2.5,
kimi-k2-thinking, the Moonshot V1 family, ...) leave the catalog.
"""

from __future__ import annotations

import json
import re
import shutil
import urllib.request
from pathlib import Path

WORKDIR = Path(__file__).resolve().parents[1]
DATA = WORKDIR / "src" / "llmcapa" / "data"
INSTALLED_DIR = Path(__file__).resolve().parents[1] / "src" / "llmcapa" / "data"
SOURCE = "https://platform.kimi.ai/docs/pricing/chat"
PRICING_MARKDOWN = SOURCE + ".md"
MODELS_SOURCE = "https://platform.kimi.ai/docs/models.md"
THINKING_SOURCE = "https://platform.kimi.ai/docs/guide/use-thinking-models.md"
VISION_SOURCE = "https://platform.kimi.ai/docs/guide/use-kimi-vision-model.md"


def _fetch_text(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read().decode("utf-8", "replace")


# --- pricing page -------------------------------------------------------


def parse_pricing_tables(html: str) -> dict[str, dict]:
    """Extract the pricing rows embedded in the pricing page payload.

    Rows appear either as a link cell (K3 table) or a plain cell (K2
    table), followed by `$X / MTok` price strings. The K3 table has five
    prices (input, output, cached input, 5m cache writes, 1h cache
    writes); the K2 table has three (no cache-write columns). Anything
    else fails closed.
    """
    patterns = (
        re.compile(r"children:`(kimi-[a-z0-9.\-]+)`\}\),((?:`\$[\d.]+ / MTok`,?)+)\]"),
        re.compile(r"\[`(kimi-[a-z0-9.\-]+)`,((?:`\$[\d.]+ / MTok`,?)+)\]"),
    )
    models: dict[str, dict] = {}
    for pattern in patterns:
        for match in pattern.finditer(html):
            model_id = match.group(1)
            prices = [
                float(value)
                for value in re.findall(r"\$([\d.]+) / MTok", match.group(2))
            ]
            if len(prices) == 5:
                entry = {
                    "series": "k3",
                    "input": prices[0],
                    "output": prices[1],
                    "cached_input": prices[2],
                    "cache_write_5m": prices[3],
                    "cache_write_1h": prices[4],
                }
            elif len(prices) == 3:
                entry = {
                    "series": "k2",
                    "input": prices[0],
                    "output": prices[1],
                    "cached_input": prices[2],
                    "cache_write_5m": None,
                    "cache_write_1h": None,
                }
            else:
                raise ValueError(f"pricing row for {model_id} has {len(prices)} prices")
            previous = models.get(model_id)
            if previous is not None and previous != entry:
                raise ValueError(f"conflicting pricing rows for {model_id}")
            models[model_id] = entry
    if not models:
        raise ValueError("no pricing rows found on the pricing page")
    return models


def parse_series_contexts(markdown: str) -> dict[str, int]:
    """Per-series context windows from the pricing page prose."""
    contexts: dict[str, int] = {}
    for series in ("K3", "K2"):
        match = re.search(
            rf"All {series} series models support a ([\d,]+)-token context window",
            markdown,
        )
        if not match:
            raise ValueError(f"no context sentence for the {series} series")
        contexts[series.lower()] = int(match.group(1).replace(",", ""))
    return contexts


# --- model list ---------------------------------------------------------


def _model_table(markdown: str, heading: str) -> dict[str, str]:
    match = re.search(
        rf"^## {re.escape(heading)}\s*$(.*?)(?=^## |\Z)",
        markdown,
        re.MULTILINE | re.DOTALL,
    )
    if not match:
        raise ValueError(f"model list section not found: {heading}")
    models: dict[str, str] = {}
    for row in re.finditer(r"^\| `([^`]+)` \| (.+?) \|$", match.group(1), re.MULTILINE):
        models[row.group(1)] = row.group(2).strip()
    if not models:
        raise ValueError(f"model list section is empty: {heading}")
    return models


def parse_model_list(markdown: str) -> tuple[dict[str, str], dict[str, str]]:
    """(current, deprecated) model ids with their official descriptions."""
    current = _model_table(markdown, "Multi-modal Model")
    deprecated = _model_table(markdown, "Deprecated Models")
    overlap = set(current) & set(deprecated)
    if overlap:
        raise ValueError(f"models listed as current and deprecated: {overlap}")
    return current, deprecated


# --- guides -------------------------------------------------------------


def _resolve_named_model(tail: str, model_ids) -> str | None:
    """Resolve a model named at the start of `tail` to its id.

    Guides name models by display name, with or without the "Kimi "
    prefix ("Kimi K3.1 Pro", "K3.1 Pro"). The longest candidate wins
    and the match must end at a boundary, so "K3" never matches the
    start of "K3.1 Pro" (its decimal point is not a boundary).
    """
    names: dict[str, str] = {}
    for model_id in model_ids:
        display = _display_name(model_id)
        names[display] = model_id
        if display.startswith("Kimi "):
            names[display[len("Kimi ") :]] = model_id
    for name in sorted(names, key=len, reverse=True):
        if tail.startswith(name):
            rest = tail[len(name) :]
            if _is_name_boundary(rest):
                return names[name]
    return None


def _is_name_boundary(rest: str) -> bool:
    if not rest:
        return True
    if rest[0].isalnum():
        return False
    if rest[0] in ".-":
        # A decimal point or hyphen continues the name when a word
        # character follows ("K3" inside "K3.1"); a trailing one at
        # the end of a sentence does not.
        return len(rest) == 1 or not rest[1].isalnum()
    return True


def parse_thinking_models(markdown: str) -> dict[str, list[str]]:
    """Reasoning effort values per model from the thinking-models guide.

    The guide's model bullets either enumerate the values or state the
    model "follows the same thinking behavior as" another listed model,
    in which case it inherits that model's values.
    """
    bullets: dict[str, str] = {}
    for match in re.finditer(
        r"^\* \*\*`(kimi-[a-z0-9.\-]+)`\*\*: (.+)$", markdown, re.MULTILINE
    ):
        bullets[match.group(1)] = match.group(2)
    if not bullets:
        raise ValueError("no thinking model bullets found")
    efforts: dict[str, list[str]] = {}
    inherits: dict[str, str] = {}
    for model_id, text in bullets.items():
        quoted: list[str] = []
        if "reasoning_effort" in text and "supports" in text:
            enumeration = text.split("supports", 1)[1].split("(default", 1)[0]
            for value in re.findall(r'"([a-z]+)"', enumeration):
                if value not in quoted:
                    quoted.append(value)
        if quoted:
            efforts[model_id] = quoted
        elif "same thinking behavior as " in text:
            tail = text.split("same thinking behavior as ", 1)[1]
            base_id = _resolve_named_model(tail, bullets)
            if base_id is None or base_id == model_id:
                raise ValueError(
                    f"unresolvable thinking-behavior reference for {model_id}"
                )
            inherits[model_id] = base_id
        else:
            raise ValueError(f"cannot derive thinking behavior for {model_id}")
    while inherits:
        progressed = False
        for model_id, base_id in list(inherits.items()):
            if base_id in efforts:
                efforts[model_id] = list(efforts[base_id])
                del inherits[model_id]
                progressed = True
        if not progressed:
            raise ValueError(f"unresolvable thinking inheritance: {inherits}")
    return efforts


def parse_vision_models(markdown: str, model_ids=None) -> set[str]:
    """Models the vision guide documents as taking text, image, and video input."""
    for line in markdown.splitlines():
        if "support text, image, and video input" in line:
            models = set(re.findall(r"`(kimi-[a-z0-9.\-]+)`", line))
            if models:
                return models
            # The guide now describes capability by series rather than
            # enumerating model IDs; intersect that statement with the live
            # official model list instead of guessing IDs.
            if re.search(r"\bK3 series models\b", line, re.IGNORECASE) and model_ids is not None:
                models = {model_id for model_id in model_ids if re.match(r"^kimi-k3(?:[.-]|$)", model_id)}
                if models:
                    return models
    raise ValueError("vision guide names no models")


def _display_name(model_id: str) -> str:
    parts = []
    for token in model_id.split("-"):
        if token == "kimi":
            parts.append("Kimi")
        elif token == "highspeed":
            parts.append("HighSpeed")
        else:
            parts.append(token[:1].upper() + token[1:])
    return " ".join(parts)


def _variant_bases(current: dict[str, str]) -> dict[str, str]:
    """Map a variant model id to the id of the model it is a variant of,
    from the model list's own descriptions ("The high-speed variant of
    Kimi K3.1 Pro ...")."""
    variants: dict[str, str] = {}
    for model_id, description in current.items():
        if "variant of " not in description:
            continue
        tail = description.split("variant of ", 1)[1]
        base_id = _resolve_named_model(tail, current)
        if base_id is None or base_id == model_id:
            raise ValueError(f"unresolvable variant reference for {model_id}")
        variants[model_id] = base_id
    return variants


# --- catalog rows ---------------------------------------------------------


def _row(
    *,
    model_id: str,
    pricing: dict,
    context_window: int,
    effort_values: list[str] | None,
    vision: bool,
    deprecation_note: str | None,
) -> dict:
    modalities = ["text"]
    if vision:
        modalities.extend(["image", "video"])
    extra: dict = {"source": SOURCE}
    if pricing["cached_input"] is not None:
        extra["cached_input_per_1m"] = pricing["cached_input"]
        # The base input price is the cache-miss price.
        extra["cache_miss_input_per_1m"] = pricing["input"]
    if pricing["cache_write_5m"] is not None:
        extra["cache_write_5m_per_1m"] = pricing["cache_write_5m"]
        extra["cache_write_1h_per_1m"] = pricing["cache_write_1h"]
    if deprecation_note:
        extra["deprecation_note"] = deprecation_note
    return {
        "provider": "moonshot",
        "model_id": model_id,
        "display_name": _display_name(model_id),
        "context_window": context_window,
        "max_output_tokens": 0,
        "input_modalities": modalities,
        "output_modalities": ["text"],
        "supports_function_calling": True,
        "supports_json_mode": True,
        "supports_streaming": True,
        "supports_vision": vision,
        "supports_reasoning": True,
        "supports_chat_completion": True,
        "supports_responses_api": False,
        "supports_reasoning_effort": effort_values is not None,
        **({"reasoning_effort_values": list(effort_values)} if effort_values else {}),
        "supports_thinking_budget": False,
        "supports_anthropic_api": False,
        "supports_google_api": False,
        "supports_fim": False,
        "tokenizer_name": "",
        "knowledge_cutoff": None,
        "deprecated": False,
        "aliases": [],
        "license_type": "api",
        "pricing": {
            "input_per_1m": pricing["input"],
            "output_per_1m": pricing["output"],
            "currency": "USD",
        },
        "extra": extra,
    }


def build(
    *,
    pricing_html: str | None = None,
    pricing_markdown: str | None = None,
    models_markdown: str | None = None,
    thinking_markdown: str | None = None,
    vision_markdown: str | None = None,
) -> list[dict]:
    if pricing_html is None:
        pricing_html = _fetch_text(SOURCE)
    if pricing_markdown is None:
        pricing_markdown = _fetch_text(PRICING_MARKDOWN)
    if models_markdown is None:
        models_markdown = _fetch_text(MODELS_SOURCE)
    if thinking_markdown is None:
        thinking_markdown = _fetch_text(THINKING_SOURCE)
    if vision_markdown is None:
        vision_markdown = _fetch_text(VISION_SOURCE)

    prices = parse_pricing_tables(pricing_html)
    contexts = parse_series_contexts(pricing_markdown)
    current, deprecated = parse_model_list(models_markdown)
    efforts = parse_thinking_models(thinking_markdown)
    vision_models = parse_vision_models(vision_markdown, current)
    variants = _variant_bases(current)

    models: list[dict] = []
    for model_id, pricing in prices.items():
        if model_id in deprecated:
            if pricing["series"] != "k2":
                raise ValueError(
                    f"deprecated model {model_id} is not in the K2 pricing table"
                )
            note = deprecated[model_id]
        else:
            # The official pricing table is authoritative for catalog
            # membership. The model guide supplements it with descriptions
            # and deprecation notes, but may lag behind newly priced models.
            note = None
        effort_values = efforts.get(model_id)
        vision = model_id in vision_models
        base_id = variants.get(model_id)
        if base_id is not None:
            # A documented variant shares its base model's documented
            # behavior unless the guides name it separately.
            if effort_values is None:
                effort_values = efforts.get(base_id)
            vision = vision or base_id in vision_models
        models.append(
            _row(
                model_id=model_id,
                pricing=pricing,
                context_window=contexts[pricing["series"]],
                effort_values=effort_values,
                vision=vision,
                deprecation_note=note,
            )
        )
    return models


def resolve_out_path() -> Path:
    for name in ("moonshot.json", "moonshotai.json"):
        p = DATA / name
        if p.exists():
            return p
    return DATA / "moonshot.json"


def main() -> None:
    models = build()
    out = resolve_out_path()
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {"models": models}
    out.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )

    if INSTALLED_DIR.exists() and out.resolve() != (INSTALLED_DIR / out.name).resolve():
        shutil.copy2(out, INSTALLED_DIR / out.name)

    priced = sum(
        1 for m in models if (m.get("pricing") or {}).get("input_per_1m") is not None
    )
    print(f"{out.name}: {len(models)} models (priced={priced})", flush=True)
    for m in models:
        p = m["pricing"]
        ch = (m.get("extra") or {}).get("cached_input_per_1m")
        print(
            f"  {m['model_id']:28} ${p['input_per_1m']}/${p['output_per_1m']}"
            f" cache_hit={ch} ctx={m['context_window']}",
            flush=True,
        )


if __name__ == "__main__":
    main()
