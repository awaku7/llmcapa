"""Fetch MiniMax catalog data from the official MiniMax documentation.

MiniMax hosts its docs on Mintlify, so every guide is also served as raw
Markdown by appending ``.md`` to the URL. That keeps this scraper limited to
the standard library instead of driving a headless browser.

``fetch_minimax_catalog()`` returns live prices as ``{model_id: entry}``.
Text models carry ``input``/``output`` (USD per 1M tokens); specialty models
carry ``specialty_price`` (USD per unit).

``fetch_minimax_specs()`` returns text-model specs derived from the API
reference pages: context windows, input content types, thinking support and
reasoning effort values, plus the maximum output tokens stated in the chat
reference schema. ``fetch_minimax_roster()`` returns the audio / image /
music model ids listed in the models overview. ``_update_minimax.py``
combines these with the bundled catalog instead of hard-coding model data.

Sources:
- https://platform.minimax.io/docs/guides/pricing-paygo
- https://platform.minimax.io/docs/guides/models-intro
- https://platform.minimax.io/docs/api-reference/text-anthropic-api
- https://platform.minimax.io/docs/api-reference/text-chat
"""

from __future__ import annotations

import re
from urllib.request import Request, urlopen

PRICING_URL = "https://platform.minimax.io/docs/guides/pricing-paygo.md"
MODELS_URL = "https://platform.minimax.io/docs/guides/models-intro.md"
ANTHROPIC_API_URL = (
    "https://platform.minimax.io/docs/api-reference/text-anthropic-api.md"
)
TEXT_CHAT_URL = "https://platform.minimax.io/docs/api-reference/text-chat.md"

_MINIMAX_MODEL = re.compile(r"MiniMax-[A-Za-z0-9][A-Za-z0-9.\-]*")
_EFFORT_VALUE = re.compile(r"`([a-z]+)`")
_MAX_OUTPUT = re.compile(
    r"For (.+?) the recommended value is [\d,]+(?:\s*\([^)]*\))?"
    r" and the maximum is ([\d,]+)"
)
_ROSTER_ID = re.compile(r"^(speech|image|music)-[a-z0-9][a-z0-9.\-]*$")
_ROSTER_LINK = re.compile(r"\[([^\]]+)\]\(")
_ROSTER_SECTIONS = {"Audio": "audio", "Image": "image", "Music": "music"}

_HTML_TAG = re.compile(r"<[^>]+>")
_PRICE = re.compile(r"\$\s*([0-9]+(?:\.[0-9]+)?)")
_MODEL_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9._-]*")
_SPEECH_MODEL = re.compile(r"\b(speech-[A-Za-z0-9._-]+)\b")


def _fetch(url: str) -> str:
    request = Request(url, headers={"User-Agent": "llmcapa catalog updater"})
    with urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8", errors="replace")


def _strip(cell: str) -> str:
    text = _HTML_TAG.sub("", cell)
    return text.replace("\\$", "$").replace("**", "").replace("~~", "").strip()


def _last_price(cell: str) -> float | None:
    prices = _PRICE.findall(cell)
    return float(prices[-1]) if prices else None


def _first_model_id(cell: str) -> str | None:
    match = _MODEL_TOKEN.search(_strip(cell))
    return match.group(0) if match else None


def _split_row(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _is_alignment(cells: list[str]) -> bool:
    return bool(cells) and all(set(c) <= set(":- ") for c in cells if c)


def _table_rows(markdown: str):
    # Mintlify splits long cells across physical lines; reassemble each logical
    # row by buffering until a line ends with the closing "|". Tabs and
    # accordions render their tables as blockquotes, so a leading ">" is
    # dropped before the row check.
    buffer = None
    for raw in markdown.splitlines():
        line = raw.strip()
        if line.startswith(">"):
            line = line.lstrip(">").strip()
        if buffer is None:
            if line.startswith("|"):
                buffer = line
        else:
            buffer = f"{buffer} {line}"
        if buffer is not None and buffer.endswith("|"):
            cells = _split_row(buffer)
            buffer = None
            if _is_alignment(cells):
                continue
            yield cells


def _store_specialty(result: dict[str, dict], model_id: str, price: float) -> None:
    entry = result.setdefault(model_id, {})
    entry.setdefault("specialty_price", price)
    lowered = model_id.lower()
    if lowered != model_id:
        result.setdefault(lowered, entry)


def _collect_text(cells: list[str], result: dict[str, dict]) -> None:
    # The unit ($ / M tokens) sits in the table header; data rows carry bare
    # prices. Callers scope this collector to the LLM pricing section.
    if len(cells) < 3 or "$" not in cells[1] or "$" not in cells[2]:
        return
    model_id = _first_model_id(cells[0])
    # A "> 512k" tier is a secondary row for the same model id.
    if not model_id or ">" in _strip(cells[0]) or model_id in result:
        return
    input_price = _last_price(cells[1])
    output_price = _last_price(cells[2])
    if input_price is None or output_price is None:
        return
    result[model_id] = {"input": input_price, "output": output_price}


def _collect_tts(cells: list[str], result: dict[str, dict]) -> None:
    model_id = None
    for cell in cells:
        match = _SPEECH_MODEL.search(_strip(cell))
        if match:
            model_id = match.group(1)
            break
    if not model_id:
        return
    price_cell = next((c for c in cells if "characters" in c and "$" in c), None)
    price = _last_price(price_cell) if price_cell else None
    if price is not None:
        _store_specialty(result, model_id, price)


def _collect_music(cells: list[str], result: dict[str, dict]) -> None:
    if not any("Music-" in _strip(c) for c in cells):
        return
    price_cell = next(
        (c for c in cells if "$" in c and ("minutes" in c or "/up-to" in c)), None
    )
    price = _last_price(price_cell) if price_cell else None
    if price is not None:
        _store_specialty(result, "Music-3.0", price)


def _collect_image(cells: list[str], result: dict[str, dict]) -> None:
    if not any(_strip(c).startswith("image-") for c in cells):
        return
    price_cell = next((c for c in cells if "per image" in c and "$" in c), None)
    price = _last_price(price_cell) if price_cell else None
    if price is not None:
        _store_specialty(result, "image-01", price)


def _section(markdown: str, heading: str) -> str:
    """Return the body of a level-2 section ("" when absent)."""
    marker = f"\n## {heading}\n"
    start = markdown.find(marker)
    if start == -1:
        return ""
    rest = markdown[start + len(marker) :]
    end = rest.find("\n## ")
    return rest if end == -1 else rest[:end]


def fetch_minimax_catalog() -> dict[str, dict]:
    """Return live MiniMax prices keyed by catalog model id."""
    markdown = _fetch(PRICING_URL)
    result: dict[str, dict] = {}
    # Text prices are collected only inside the LLM section: other sections
    # (e.g. Context-IR under Video) reuse the same table shape for models
    # that are not chat models.
    for cells in _table_rows(_section(markdown, "LLM")):
        _collect_text(cells, result)
    for cells in _table_rows(markdown):
        _collect_tts(cells, result)
        _collect_music(cells, result)
        _collect_image(cells, result)
    if not result:
        raise RuntimeError("no MiniMax prices found in official docs")
    return result


def _context_windows(markdown: str) -> dict[str, int]:
    """Model id -> context window, from the Anthropic API page's model table.

    Other tables on the page never pair a bare model id with a plain number
    in the second column, so scanning every table is safe.
    """
    result: dict[str, int] = {}
    for cells in _table_rows(markdown):
        if len(cells) < 2:
            continue
        name = _strip(cells[0])
        if not _MINIMAX_MODEL.fullmatch(name):
            continue
        digits = re.sub(r"[^\d]", "", cells[1])
        if digits:
            result[name] = int(digits)
    return result


def _field_support(markdown: str) -> tuple[list[str], bool]:
    """Input modalities and tool support from the Messages Field Support table."""
    modalities: list[str] = []
    function_calling = False
    for cells in _table_rows(markdown):
        if len(cells) < 2:
            continue
        match = re.fullmatch(r'type="([a-z_]+)"', _strip(cells[0]).strip("`"))
        if not match:
            continue
        kind = match.group(1)
        if kind in ("text", "image", "video"):
            if kind not in modalities:
                modalities.append(kind)
        elif kind == "tool_use":
            function_calling = True
    modalities.sort(key=["text", "image", "video"].index)
    return modalities, function_calling


def _effort_values(markdown: str) -> dict[str, list[str]]:
    """Model id -> reasoning effort values, from the output_config.effort row."""
    result: dict[str, list[str]] = {}
    for cells in _table_rows(markdown):
        if not cells or "output_config.effort" not in cells[0]:
            continue
        text = " ".join(_strip(c) for c in cells)
        if "Accepts" not in text:
            continue
        before, _, after = text.partition("Accepts")
        values: list[str] = []
        for value in _EFFORT_VALUE.findall(after.split(";")[0]):
            if value not in values:
                values.append(value)
        for model in _MINIMAX_MODEL.findall(before):
            result[model] = values
    return result


def _thinking_models(markdown: str) -> set[str]:
    """Model ids whose table rows describe thinking behaviour."""
    result: set[str] = set()
    for cells in _table_rows(markdown):
        if len(cells) < 3:
            continue
        name = _strip(cells[0]).strip("`")
        if _MINIMAX_MODEL.fullmatch(name) and "thinking" in " ".join(cells[1:]).lower():
            result.add(name)
    return result


def _max_output_tokens(markdown: str) -> dict[str, int]:
    """Model id -> maximum output tokens, from the chat reference schema text."""
    text = re.sub(r"\s+", " ", markdown)
    result: dict[str, int] = {}
    for match in _MAX_OUTPUT.finditer(text):
        maximum = int(match.group(2).replace(",", ""))
        for model in _MINIMAX_MODEL.findall(match.group(1)):
            result[model] = maximum
    return result


def parse_minimax_text_specs(
    anthropic_markdown: str, chat_markdown: str
) -> dict[str, dict]:
    """Derive text-model specs from the official API reference pages."""
    modalities, function_calling = _field_support(anthropic_markdown)
    efforts = _effort_values(anthropic_markdown)
    thinking = _thinking_models(anthropic_markdown)
    max_outputs = _max_output_tokens(chat_markdown)
    specs: dict[str, dict] = {}
    for model_id, context in _context_windows(anthropic_markdown).items():
        spec: dict = {"context_window": context}
        if modalities:
            spec["input_modalities"] = modalities
            spec["supports_function_calling"] = function_calling
        if model_id in thinking:
            spec["supports_reasoning"] = True
        if model_id in efforts:
            spec["reasoning_effort_values"] = efforts[model_id]
        if model_id in max_outputs:
            spec["max_output_tokens"] = max_outputs[model_id]
        specs[model_id] = spec
    return specs


def fetch_minimax_specs() -> dict[str, dict]:
    """Return live MiniMax text-model specs keyed by model id."""
    specs = parse_minimax_text_specs(_fetch(ANTHROPIC_API_URL), _fetch(TEXT_CHAT_URL))
    if not specs:
        raise RuntimeError("no MiniMax text model specs found in official docs")
    return specs


def _roster_input_modalities(row_text: str) -> list[str]:
    """Input modalities stated in one overview row's description.

    Every roster model takes a text prompt; the overview adds a
    non-text input only where it says so: image-to-image models take
    an image, and cover generation takes a reference audio.
    """
    lowered = row_text.lower()
    modalities = ["text"]
    if "image-to-image" in lowered or "image to image" in lowered:
        modalities.append("image")
    if "reference audio" in lowered:
        modalities.append("audio")
    return modalities


def parse_minimax_roster(markdown: str) -> dict[str, dict]:
    """Model id -> roster entry for the audio / image / music sections.

    Each entry carries the section category and the input modalities
    derived from the row's description. Only those sections use bare
    api ids as link text; the language and video sections use display
    names, so they are not roster sources.
    """
    result: dict[str, dict] = {}
    category = None
    for raw in markdown.splitlines():
        line = raw.strip()
        if line.startswith("### "):
            category = _ROSTER_SECTIONS.get(line[4:].strip())
            continue
        if category is None or "|" not in line:
            continue
        first_cell = line.lstrip(">").strip().strip("|").split("|")[0]
        match = _ROSTER_LINK.search(first_cell)
        if match and _ROSTER_ID.match(match.group(1).strip()):
            result[match.group(1).strip()] = {
                "category": category,
                "input_modalities": _roster_input_modalities(line),
            }
    return result


def fetch_minimax_roster() -> dict[str, dict]:
    """Return the audio / image / music model ids listed in the overview."""
    return parse_minimax_roster(_fetch(MODELS_URL))


if __name__ == "__main__":
    import json

    print(json.dumps(fetch_minimax_catalog(), ensure_ascii=False, indent=2))
