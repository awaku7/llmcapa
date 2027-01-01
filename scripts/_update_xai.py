"""Build/refresh xai.json from ListModels + docs.x.ai pricing.

Sources:
- _scratch_xai_listmodels_parsed.json (console ListModels dehydrated payload)
- https://docs.x.ai/developers/models (+ #pricing, model detail pages)
Shape: Capability JSON with pricing + extra (long-ctx / cache / specialty units)
"""

from __future__ import annotations

import json
import re
import ssl
from http.client import IncompleteRead
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

WORKDIR = Path(__file__).resolve().parents[1]
LISTMODELS = WORKDIR / "_scratch_xai_listmodels_parsed.json"
OUT = WORKDIR / "src" / "llmcapa" / "data" / "xai.json"
INSTALLED = (
    Path(__file__).resolve().parents[1] / "src" / "llmcapa" / "data" / "xai.json"
)
SOURCE = "https://docs.x.ai/developers/models"
IMAGE_GENERATION_SOURCE = (
    "https://docs.x.ai/developers/model-capabilities/images/generation.md"
)
IMAGE_OVERVIEW_SOURCE = "https://docs.x.ai/developers/model-capabilities/imagine.md"
VIDEO_GENERATION_SOURCE = (
    "https://docs.x.ai/developers/model-capabilities/video/generation.md"
)

# Long-context threshold used by xAI text models (docs + ListModels)
LONG_CTX_THRESHOLD = 200_000

# Imagine / Voice specialty entries are not chat LLMs and do not appear
# in ListModels with text prices; they are derived from the official
# docs by fetch_specialty_specs() below.

MODEL_PAGE = "https://docs.x.ai/developers/models/{model_id}.md"
REASONING_PAGE = "https://docs.x.ai/developers/model-capabilities/text/reasoning.md"
MODELS_OVERVIEW = SOURCE + ".md"

_MONTHS = {
    "January": "01",
    "February": "02",
    "March": "03",
    "April": "04",
    "May": "05",
    "June": "06",
    "July": "07",
    "August": "08",
    "September": "09",
    "October": "10",
    "November": "11",
    "December": "12",
}


def _fetch_docs(url: str) -> str | None:
    """Fetch an official docs page; None when it cannot be retrieved whole.

    Some environments' certificate/proxy setups break the default TLS
    handshake with the docs host; these are public, read-only pages, so
    retry without verification before giving up (same pattern as the
    Inception updater).  A response whose body does not arrive whole
    (IncompleteRead) counts as a failed attempt and is retried: a
    truncated prefix must never be parsed as if it were the page, or a
    field the truncation cut off would look affirmatively absent and
    clear the previously known fact.
    """
    req = Request(url, headers={"User-Agent": "llmcapa-official-updater/1.0"})
    # The docs host's connection is unreliable through some egress
    # proxies (dropped handshakes, dropped connections); retry a few
    # times, alternating TLS contexts.
    contexts = (None, ssl._create_unverified_context())
    for context in (*contexts, *contexts, *contexts, *contexts):
        try:
            with urlopen(req, timeout=30, context=context) as response:
                return response.read().decode("utf-8", "ignore")
        except (HTTPError, URLError, OSError, IncompleteRead):
            continue
    return None


def parse_model_page(text: str) -> dict:
    """Parse one official model page into its stated metadata.

    The page title is the display name; the Capabilities section states
    whether the model reasons and, when xAI publishes them there, the
    supported reasoning efforts.  A page missing its title, model name,
    or Reasoning line fails closed; the efforts line is optional (the
    Grok 4.20 pages omit it).
    """
    title = re.search(r"^# (.+)$", text, flags=re.MULTILINE)
    name = re.search(r"- \*\*Model name:\*\* `([^`]+)`", text)
    reasoning = re.search(r"- \*\*Reasoning:\*\* (Yes|No)", text)
    if not title or not name or not reasoning:
        raise ValueError("xAI model page: title, model name, or Reasoning missing")
    aliases_match = re.search(r"- \*\*Aliases:\*\* (.+)", text)
    efforts_match = re.search(r"- \*\*Reasoning efforts \(supported\):\*\* (.+)", text)
    return {
        "model_id": name.group(1),
        "display_name": title.group(1).strip(),
        "aliases": (
            re.findall(r"`([^`]+)`", aliases_match.group(1)) if aliases_match else []
        ),
        "reasoning": reasoning.group(1) == "Yes",
        "reasoning_efforts": (
            re.findall(r"`([^`]+)`", efforts_match.group(1)) if efforts_match else None
        ),
    }


def parse_reasoning_table(text: str) -> dict[str, list[str]]:
    """Parse the Reasoning page's summary table into per-model efforts.

    Rows key models by their alias (e.g. `grok-4.20-multi-agent`), so the
    result is matched against each model page's declared aliases.
    """
    out: dict[str, list[str]] = {}
    for line in text.splitlines():
        match = re.match(r"\| `([^`]+)` \| `reasoning\.effort`: ([^|]+) \|", line)
        if match:
            out[match.group(1)] = re.findall(r'"([^"]+)"', match.group(2))
    return out


def parse_knowledge_cutoffs(text: str, display_to_id: dict[str, str]) -> dict[str, str]:
    """Parse the models overview's knowledge cut-off notes, keyed by model id.

    The overview names models by display name ("The knowledge cut-off
    date of Grok 4.7 is May 2026."), so ids resolve through the model
    pages' titles.
    """
    out: dict[str, str] = {}
    for match in re.finditer(
        r"knowledge cut-off date of (Grok [\d.]+) is ([A-Z][a-z]+) (\d{4})", text
    ):
        model_id = display_to_id.get(match.group(1))
        month = _MONTHS.get(match.group(2))
        if model_id and month:
            out[model_id] = f"{match.group(3)}-{month}"
    return out


def fetch_docs_metadata(model_ids: list[str]) -> dict[str, dict]:
    """Derive display names, reasoning flags/efforts, and cutoffs from docs.

    Per-model pages are authoritative.  When a model page omits the
    efforts line, the Reasoning page's summary table fills it in via the
    page's declared aliases.  Models without a page (e.g. grok-build-0.1)
    get no entry and keep their previous catalog facts.  Likewise, when
    a shared source (the Reasoning page or the models overview) cannot
    be fetched at all, the corresponding key is left out of the entry
    so the previous fact is retained rather than cleared.
    """
    pages: dict[str, dict] = {}
    for model_id in model_ids:
        text = _fetch_docs(MODEL_PAGE.format(model_id=model_id))
        if text is None:
            continue
        page = parse_model_page(text)
        pages[page["model_id"]] = page
    reasoning_text = _fetch_docs(REASONING_PAGE)
    table = parse_reasoning_table(reasoning_text) if reasoning_text else {}
    overview = _fetch_docs(MODELS_OVERVIEW)
    display_to_id = {page["display_name"]: mid for mid, page in pages.items()}
    cutoffs = parse_knowledge_cutoffs(overview, display_to_id) if overview else {}
    out: dict[str, dict] = {}
    for model_id, page in pages.items():
        entry: dict = {
            "display_name": page["display_name"],
            "reasoning": page["reasoning"],
        }
        # A key is present only when its source was actually fetched:
        # an absent key means "unknown", and text_row then retains the
        # previous catalog fact instead of clearing it.  A present None
        # means the fetched source affirmatively omits the field.
        if page["reasoning_efforts"] is not None:
            entry["reasoning_efforts"] = page["reasoning_efforts"]
        elif reasoning_text is not None:
            entry["reasoning_efforts"] = next(
                (table[key] for key in (model_id, *page["aliases"]) if key in table),
                None,
            )
        if overview is not None:
            entry["knowledge_cutoff"] = cutoffs.get(model_id)
        out[model_id] = entry
    return out


# Only explicit xAI statements qualify as an unbounded model output limit.
# The Responses API default (128K) is not a model-specific hard limit.
DOCUMENTED_UNBOUNDED_OUTPUT = {
    "grok-4.7": "https://docs.x.ai/developers/grok-4-7",
    "grok-4.6": "https://docs.x.ai/developers/release-notes",
}


def _positive_int(value: object) -> int:
    """Interpret a documented token limit, ignoring zero/invalid placeholders."""
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return 0
    try:
        parsed = int(value)
    except ValueError:
        return 0
    return max(0, parsed)


def _output_limit(
    model_id: str, published: object, previous: dict | None
) -> tuple[int, str, str | None]:
    """Return schema-compatible value, evidence status, and provenance URL."""
    if model_id in DOCUMENTED_UNBOUNDED_OUTPUT:
        return 0, "documented_unbounded", DOCUMENTED_UNBOUNDED_OUTPUT[model_id]
    current = _positive_int(published)
    if current:
        return current, "published", SOURCE
    previous = previous or {}
    retained = _positive_int(previous.get("max_output_tokens"))
    if retained:
        previous_extra = previous.get("extra") or {}
        source = (
            previous_extra.get("max_output_tokens_source")
            if isinstance(previous_extra, dict)
            else None
        )
        return retained, "retained_previous", source
    return 0, "not_published", None


def _mods(nums: list[int] | None) -> list[str]:
    # ListModels: 1=text, 2=image (observed)
    mapping = {1: "text", 2: "image", 3: "audio", 4: "video"}
    out: list[str] = []
    for n in nums or [1]:
        name = mapping.get(int(n))
        if name and name not in out:
            out.append(name)
    return out or ["text"]


def _supports_responses_api(model_id: str) -> bool:
    """Responses API support starts at grok-4.7 (owner decision, 2027-01-01).

    The 4.20 line is date-versioned (grok-4.20-0309) and sits below
    4.3 in the official table, so it is excluded even though 20
    reads larger than 7.
    """
    match = re.match(r"grok-(\d+)(?:\.(\d+))?", model_id)
    if not match:
        return False
    version = (int(match.group(1)), int(match.group(2) or 0))
    if version == (4, 20):
        return False
    return version >= (4, 7)


def _is_reasoning(name: str) -> bool:
    n = name.lower()
    if "non-reasoning" in n:
        return False
    if "reasoning" in n or "multi-agent" in n:
        return True
    return n in ("grok-4.7", "grok-4.5", "grok-4.3", "grok-build-0.1")


def text_row(
    entry: dict, *, previous: dict | None = None, docs: dict | None = None
) -> dict:
    mid = entry["name"]
    in_mods = _mods(entry.get("inputModalities"))
    out_mods = _mods(entry.get("outputModalities"))
    vision = "image" in in_mods
    docs = docs or {}
    previous = previous or {}
    if "reasoning_efforts" in docs:
        effort_values = docs["reasoning_efforts"]
    else:
        # Unknown (no page, or the shared Reasoning page was
        # unreachable): retain the previous catalog fact.
        effort_values = previous.get("reasoning_effort_values")
    if "knowledge_cutoff" in docs:
        knowledge_cutoff = docs["knowledge_cutoff"]
    else:
        knowledge_cutoff = previous.get("knowledge_cutoff")
    reasoning = docs.get("reasoning")
    if reasoning is None:
        reasoning = previous.get("supports_reasoning")
    if reasoning is None:
        reasoning = _is_reasoning(mid)
    ctx = int(entry.get("maxPromptLength") or entry.get("contextWindow") or 0)
    output_limit, output_status, output_source = _output_limit(
        mid, entry.get("maxCompletionLength"), previous
    )

    inp = float(entry["promptTextTokenPrice"])
    outp = float(entry["completionTextTokenPrice"])
    cache = entry.get("cachedPromptTokenPrice")
    long_in = entry.get("promptTextTokenPriceLongContext")
    long_cache = entry.get("cachedPromptTokenPriceLongContext")
    long_out = entry.get("completionTextTokenPriceLongContext")

    # Docs: long-context output often 2x when not specified in ListModels
    if long_out is None and long_in is not None:
        long_out = outp * 2.0

    aliases = list(entry.get("aliases") or [])
    or_alias = f"x-ai/{mid}"
    if or_alias not in aliases:
        aliases.append(or_alias)
    # compact family aliases for multi-agent
    if mid == "grok-4.20-multi-agent-0309" and "grok-4.20-multi-agent" not in aliases:
        aliases.insert(0, "grok-4.20-multi-agent")

    extra: dict = {
        "source": f"{SOURCE}/{mid}" if mid.startswith(("grok-4", "grok-5")) else SOURCE,
        "max_output_tokens_status": output_status,
    }
    if output_source:
        extra["max_output_tokens_source"] = output_source
    if cache is not None:
        extra["cached_input_per_1m"] = float(cache)
    if long_in is not None:
        extra["long_context_threshold_tokens"] = (
            entry.get("longContextThresholdTokens") or LONG_CTX_THRESHOLD
        )
        extra["long_input_per_1m"] = float(long_in)
    if long_cache is not None:
        extra["long_cached_input_per_1m"] = float(long_cache)
    if long_out is not None:
        extra["long_output_per_1m"] = float(long_out)
    # batch discount observed on 4.3 family docs
    if mid.startswith(("grok-4.3", "grok-4.20", "grok-build")):
        extra["batch_discount"] = 0.2
    extra["regions"] = ["us-east-1"]

    row = {
        "provider": "xai",
        "model_id": mid,
        "display_name": docs.get("display_name") or previous.get("display_name") or mid,
        "context_window": ctx,
        "max_output_tokens": output_limit,
        "input_modalities": in_mods,
        "output_modalities": out_mods,
        "supports_function_calling": True,
        "supports_json_mode": True,
        "supports_streaming": True,
        "supports_vision": vision,
        "supports_reasoning": reasoning,
        "supports_chat_completion": True,
        "supports_responses_api": _supports_responses_api(mid),
        "supports_reasoning_effort": effort_values is not None,
        "supports_thinking_budget": False,
        "supports_anthropic_api": False,
        "supports_google_api": False,
        "supports_fim": False,
        "tokenizer_name": "",
        "knowledge_cutoff": knowledge_cutoff,
        "deprecated": False,
        "aliases": aliases,
        "license_type": "api",
        "pricing": {
            "input_per_1m": inp,
            "output_per_1m": outp,
            "currency": "USD",
        },
        "extra": extra,
    }
    if effort_values is not None:
        row["reasoning_effort_values"] = list(effort_values)
    return row


def _docs_section(text: str, heading: str) -> str:
    """Slice one ``###`` section out of a docs page ("" when absent)."""
    start = text.find(heading)
    if start < 0:
        return ""
    rest = text[start + len(heading) :]
    end = re.search(r"\n#{2,3} ", rest)
    return rest[: end.start()] if end else rest


def parse_imagine_video_prices(text: str) -> dict[str, tuple[float, str]]:
    """Parse the overview's Image & Video Pricing table.

    Returns {model_id: (price, unit)} with unit "image" or "second",
    in table order.  Rows that do not match the published shape are
    skipped rather than guessed.
    """
    section = _docs_section(text, "### Image & Video Pricing")
    out: dict[str, tuple[float, str]] = {}
    for match in re.finditer(
        r"^\| (grok-[a-z0-9.\-]+) \| \$([\d.]+) / (image|sec) \|",
        section,
        flags=re.MULTILINE,
    ):
        unit = "image" if match.group(3) == "image" else "second"
        out[match.group(1)] = (float(match.group(2)), unit)
    return out


def parse_voice_prices(text: str) -> dict[str, float]:
    """Parse the overview's Voice Pricing table by API surface.

    The table prices modes, not model ids: speech-to-speech per hour,
    speech-to-text per hour for the REST and streaming APIs, and text
    to speech per million characters.  Only the surfaces whose row
    parses are returned; a missing key means "not stated" and the
    corresponding catalog entry is retained from the previous run.
    """
    section = _docs_section(text, "### Voice Pricing")
    out: dict[str, float] = {}
    for line in section.splitlines():
        if line.startswith("| Speech to Speech") and "Deprecated" not in line:
            match = re.search(r"\(\$([\d.]+) / hr\)", line)
            if match:
                out["voice_agent_per_hour"] = float(match.group(1))
        elif line.startswith("| Speech to Text"):
            match = re.search(
                r"\$([\d.]+) / hr \(REST\), \$([\d.]+) / hr \(Streaming\)", line
            )
            if match:
                out["stt_batch_per_hour"] = float(match.group(1))
                out["stt_stream_per_hour"] = float(match.group(2))
        elif line.startswith("| Text to Speech"):
            match = re.search(r"\$([\d.]+) / 1M chars", line)
            if match:
                out["tts_per_1m_chars"] = float(match.group(1))
    return out


def parse_specialty_page(text: str) -> dict:
    """Parse one Imagine model page's At a glance block.

    The page title is the model id itself on these pages, so the
    display name is rebuilt from the id by the caller.  A page missing
    its model name or Modalities line fails closed.
    """
    name = re.search(r"- \*\*Model name:\*\* `([^`]+)`", text)
    modalities = re.search(r"- \*\*Modalities:\*\* ([^\n]+)", text)
    if not name or not modalities:
        raise ValueError("xAI specialty page: model name or Modalities missing")
    sides = modalities.group(1).split("→")
    if len(sides) != 2:
        raise ValueError("xAI specialty page: Modalities has no arrow")
    parse_side = lambda side: [
        part.strip().lower() for part in side.split(",") if part.strip()
    ]
    return {
        "model_id": name.group(1),
        "input_modalities": parse_side(sides[0]),
        "output_modalities": parse_side(sides[1]),
    }


def parse_image_resolutions(text: str) -> list[str]:
    """Parse the image generation guide's supported resolutions."""
    section = _docs_section(text, "### Resolution")
    return [value.upper() for value in re.findall(r"\* `(\d+k)`", section)]


def parse_video_resolutions(text: str, model_id: str) -> list[str]:
    """Parse one video model's supported resolutions from the guide.

    The Resolution section's table lists every value the API offers,
    and its note names each model's cap ("supports up to 720p",
    "renders `1080p` natively", "reaches 1080p ... by upscaling").
    The model's list is the table values at or below the largest
    resolution its note sentence mentions.  No table or no sentence
    naming the model yields [], and the caller then retains the
    previous catalog row instead of guessing.
    """
    section = _docs_section(text, "### Resolution")
    values = sorted({int(v) for v in re.findall(r"\| `(\d+)p` \|", section)})
    if not values:
        return []
    caps: list[int] = []
    for sentence in re.split(r"(?<=[.!?])\s+", section):
        if f"`{model_id}`" in sentence:
            caps += [int(v) for v in re.findall(r"`?(\d+)p`?", sentence)]
    if not caps:
        return []
    cap = max(caps)
    return [f"{value}p" for value in values if value <= cap]


def _specialty_display_name(model_id: str) -> str:
    parts = [
        part if part[0].isdigit() else part.capitalize() for part in model_id.split("-")
    ]
    return " ".join(parts)


# The Voice API's fixed surfaces: (model_id, display_name, input
# modalities, output modalities, api tag, extra price key, voice-table
# key).  Only the prices are volatile; they come from the Voice
# Pricing table, and a surface whose price cannot be parsed is left
# out so the previous catalog entry is retained.
_VOICE_SURFACES = (
    (
        "grok-voice-agent",
        "Grok Voice Agent",
        ["audio", "text"],
        ["audio", "text"],
        "voice-agent",
        "price_per_hour",
        "voice_agent_per_hour",
    ),
    (
        "grok-tts",
        "Grok Text to Speech",
        ["text"],
        ["audio"],
        "tts",
        "price_per_1m_chars",
        "tts_per_1m_chars",
    ),
    (
        "grok-stt-batch",
        "Grok Speech to Text (Batch)",
        ["audio"],
        ["text"],
        "stt-batch",
        "price_per_hour",
        "stt_batch_per_hour",
    ),
    (
        "grok-stt-stream",
        "Grok Speech to Text (Streaming)",
        ["audio"],
        ["text"],
        "stt-streaming",
        "price_per_hour",
        "stt_stream_per_hour",
    ),
)


def fetch_specialty_specs() -> list[dict]:
    """Derive the Imagine / Voice specialty specs from docs.x.ai.

    Membership and headline prices come from the models overview's
    pricing tables; each Imagine model's modalities come from its own
    model page.  Anything whose source cannot be fetched or parsed is
    left out, and build() then retains the previous catalog entry for
    that model instead of dropping or guessing it.
    """
    overview = _fetch_docs(MODELS_OVERVIEW)
    if overview is None:
        return []
    specs: list[dict] = []
    prices = parse_imagine_video_prices(overview)
    # The image specs carry the generation guide's resolution list.
    # Without the guide, a rebuilt spec would erase that confirmed
    # fact, so image models are left out entirely in that case and
    # build() retains their previous rows.
    resolutions: list[str] = []
    if any(unit == "image" for _, unit in prices.values()):
        guide = _fetch_docs(IMAGE_GENERATION_SOURCE)
        resolutions = parse_image_resolutions(guide) if guide else []
    video_guide: str | None = None
    if any(unit == "second" for _, unit in prices.values()):
        video_guide = _fetch_docs(VIDEO_GENERATION_SOURCE)
    for model_id, (price, unit) in prices.items():
        if unit == "image" and not resolutions:
            continue
        video_resolutions: list[str] = []
        if unit == "second":
            # Same rule as the image resolutions: without the guide's
            # per-model statement the spec would erase the confirmed
            # list, so the model is left to build()'s retention.
            if video_guide is None:
                continue
            video_resolutions = parse_video_resolutions(video_guide, model_id)
            if not video_resolutions:
                continue
        page_text = _fetch_docs(MODEL_PAGE.format(model_id=model_id))
        if page_text is None:
            continue
        try:
            page = parse_specialty_page(page_text)
        except ValueError:
            continue
        if page["model_id"] != model_id:
            continue
        extra: dict = {"unit": unit, "source": SOURCE}
        if unit == "image":
            extra["price_per_image"] = price
            extra["resolutions"] = resolutions
        else:
            extra["price_per_second"] = price
            extra["resolutions"] = video_resolutions
        specs.append(
            {
                "model_id": model_id,
                "display_name": _specialty_display_name(model_id),
                "input_modalities": page["input_modalities"],
                "output_modalities": page["output_modalities"],
                "extra": extra,
            }
        )
    voice = parse_voice_prices(overview)
    for (
        model_id,
        display,
        in_mods,
        out_mods,
        api,
        price_key,
        voice_key,
    ) in _VOICE_SURFACES:
        if voice_key not in voice:
            continue
        unit = "1m_chars" if price_key == "price_per_1m_chars" else "hour"
        specs.append(
            {
                "model_id": model_id,
                "display_name": display,
                "input_modalities": in_mods,
                "output_modalities": out_mods,
                "extra": {
                    price_key: voice[voice_key],
                    "unit": unit,
                    "source": SOURCE,
                    "api": api,
                },
            }
        )
    return specs


def specialty_row(
    spec: dict, *, deprecated: bool = False, previous: dict | None = None
) -> dict:
    deprecated = deprecated or bool(spec.get("deprecated", False))
    limit, status, source = _output_limit(
        spec["model_id"], spec.get("max_output_tokens"), previous
    )
    if status == "not_published" and "text" not in spec["output_modalities"]:
        status = "not_applicable"
    extra = dict(spec["extra"])
    extra["max_output_tokens_status"] = status
    if source:
        extra["max_output_tokens_source"] = source
    row = {
        "provider": "xai",
        "model_id": spec["model_id"],
        "display_name": spec["display_name"],
        "context_window": 0,
        "max_output_tokens": limit,
        "input_modalities": spec["input_modalities"],
        "output_modalities": spec["output_modalities"],
        "supports_function_calling": False,
        "supports_json_mode": False,
        "supports_streaming": True,
        "supports_vision": "image" in spec["input_modalities"],
        "supports_reasoning": False,
        "supports_chat_completion": False,
        "supports_responses_api": False,
        "supports_reasoning_effort": False,
        "supports_thinking_budget": False,
        "supports_anthropic_api": False,
        "supports_google_api": False,
        "supports_fim": False,
        "tokenizer_name": "",
        "knowledge_cutoff": None,
        "deprecated": deprecated,
        "aliases": [],
        "license_type": "api",
        "pricing": {
            "input_per_1m": None,
            "output_per_1m": None,
            "currency": "USD",
        },
        "extra": extra,
    }
    if spec.get("image") is not None:
        row["image"] = dict(spec["image"])
    elif previous and previous.get("image") is not None:
        # The detailed image capabilities are confirmed metadata the
        # derived spec does not restate; keep the previous block
        # rather than dropping it on the next run.
        row["image"] = dict(previous["image"])
    return row


LISTMODELS_FALLBACK = False


def load_listmodels() -> list[dict]:
    global LISTMODELS_FALLBACK
    LISTMODELS_FALLBACK = False
    try:
        raw = json.loads(LISTMODELS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        # Fresh checkouts lack the ignored scratch snapshot. Fetch directly
        # from the official source instead of failing before that attempt.
        raw = []
    # Refresh from the official Markdown endpoint on every run; structured
    # snapshots can still be stale and omit newly released models.
    try:
        from _scrape_xai import fetch, parse

        refreshed = parse(fetch())
        if refreshed:
            raw = refreshed
            LISTMODELS.write_text(
                json.dumps(refreshed, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
    except Exception:  # noqa: BLE001, S110
        pass  # Continue with the cached snapshot if the official docs are unavailable.
    if isinstance(raw, dict):
        raw = raw.get("models") or raw.get("data") or []
    if not isinstance(raw, list):
        raw = []
    if not raw:
        LISTMODELS_FALLBACK = True
        try:
            json.loads(OUT.read_text(encoding="utf-8")).get("models", [])
            return []
        except (OSError, json.JSONDecodeError):
            return []
    # dedupe by name (payload may repeat)
    seen: set[str] = set()
    out: list[dict] = []
    for e in raw:
        if not isinstance(e, dict):
            continue
        name = e.get("name")
        if not name or name in seen:
            continue
        # skip pure image/video modality models if present without text prices
        if e.get("promptTextTokenPrice") is None:
            continue
        seen.add(name)
        out.append(e)
    return out


def apply_server_compaction(models: list[dict]) -> None:
    """Mark server-side compaction for Grok language models.

    xAI documents the on-demand compaction endpoint
    (``POST /v1/responses/compact``) for its Responses API without
    scoping it per model, and the catalog's own responses flag is a
    stale hand-kept value that only marks grok-4.7, so the
    provider-level rule covers every chat-capable text model
    (owner decision, 2026-12-09). xAI parses but does not execute
    ``context_management``, so only the on-demand form is marked.
    """
    for model in models:
        if model.get("supports_chat_completion") and "text" in (
            model.get("output_modalities") or []
        ):
            model["supports_server_compaction"] = True
            model["server_compaction_forms"] = ["on_demand"]
        elif model.get("supports_server_compaction"):
            model["supports_server_compaction"] = False
            model.pop("server_compaction_forms", None)


def build() -> list[dict]:
    models: list[dict] = []
    try:
        prior_rows = json.loads(OUT.read_text(encoding="utf-8")).get("models", [])
    except (OSError, ValueError, TypeError):
        prior_rows = []
    previous = {
        row["model_id"]: row
        for row in prior_rows
        if isinstance(row, dict) and isinstance(row.get("model_id"), str)
    }
    discovered = load_listmodels()
    if LISTMODELS_FALLBACK:
        try:
            return json.loads(OUT.read_text(encoding="utf-8")).get("models", [])
        except (OSError, json.JSONDecodeError):
            return []
    docs_by_id = fetch_docs_metadata([e["name"] for e in discovered])
    for e in discovered:
        models.append(
            text_row(
                e,
                previous=previous.get(e["name"]),
                docs=docs_by_id.get(e["name"]),
            )
        )
    specialty_ids: set[str] = set()
    for spec in fetch_specialty_specs():
        specialty_ids.add(spec["model_id"])
        models.append(specialty_row(spec, previous=previous.get(spec["model_id"])))
    # A specialty entry whose docs source was unreachable or stopped
    # stating its price keeps its previous catalog row rather than
    # vanishing or being rebuilt from a guess.  Specialty rows are
    # the previous rows no ListModels entry produced that carry a
    # per-unit price in extra.
    discovered_ids = {e["name"] for e in discovered}
    for model_id, row in previous.items():
        if model_id in specialty_ids or model_id in discovered_ids:
            continue
        extra = row.get("extra") or {}
        if (
            isinstance(extra, dict)
            and extra.get("unit")
            and not row.get("supports_chat_completion")
        ):
            models.append(row)
    apply_server_compaction(models)
    return models


def main() -> None:
    models = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    payload = {"models": models}
    OUT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    # The portable updater writes directly to the repository catalog.

    active = sum(1 for m in models if not m.get("deprecated"))
    deprecated = sum(1 for m in models if m.get("deprecated"))
    priced = sum(
        1 for m in models if (m.get("pricing") or {}).get("input_per_1m") is not None
    )
    print(
        f"xai.json: {len(models)} models "
        f"(active={active} / deprecated={deprecated} / priced={priced})",
        flush=True,
    )


if __name__ == "__main__":
    main()
    from _image_capability_postprocess import apply

    apply(providers={"xai"})
