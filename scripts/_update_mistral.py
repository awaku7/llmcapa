"""Build mistral.json from the static-HTML scrape (_scratch_mistral_scrape_full.json).

Source: https://docs.mistral.ai/models + direct model pages (/models/<slug>)
Scraper: scripts/_scrape_mistral.py (plain urllib, no browser needed)
Shape: xai-style Capability JSON with pricing + extra.source
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

WORKDIR = Path(__file__).resolve().parents[1]
SCRAPE = WORKDIR / "_scratch_mistral_scrape_full.json"
OUT = WORKDIR / "src" / "llmcapa" / "data" / "mistral.json"
INSTALLED = (
    Path(__file__).resolve().parents[1] / "src" / "llmcapa" / "data" / "mistral.json"
)

# Known multimodal (vision) families on Mistral API (chat + image)
VISION_NAME_RE = re.compile(
    r"pixtral|mistral medium|mistral large|mistral small|ministral|magistral|ocr",
    re.IGNORECASE,
)
# Explicitly not vision
NO_VISION_RE = re.compile(
    r"codestral|embed|moderation|voxtral|tts|transcribe|mathstral|mixtral|mamba|nemo|leanstral|saba|next|7b",
    re.IGNORECASE,
)

SIDEBAR_JUNK = {
    "ocr",
    "labs",
    "lab",
    "codestral",
    "leanstral",
    "mistral",
    "ministral",
    "magistral",
    "devstral",
    "pixtral",
    "voxtral",
    "mixtral",
}


def _slug_to_api_id(slug: str) -> str:
    """Convert card slug date segments to compact API id style.
    e.g. voxtral-mini-25-07 -> voxtral-mini-2507; mistral-medium-3-5-26-04 -> mistral-medium-3-5
    """
    s = slug
    # collapse trailing YY-MM date: -25-07 -> -2507, -26-03 -> -2603
    s2 = re.sub(r"-(\d{2})-(\d{2})$", r"-\1\2", s)
    return s2


def pick_model_id(m: dict, slug: str) -> str:
    cands = m.get("idCandidates") or []
    good = []
    for c in cands:
        if not isinstance(c, str):
            continue
        cl = c.lower()
        if cl in SIDEBAR_JUNK:
            continue
        # API ids: lowercase, may include open-/labs- and digits
        if not re.fullmatch(r"[a-z][a-z0-9._-]{2,80}", c):
            continue
        if re.search(r"\d|labs-|open-", c):
            good.append(c)
    if not good:
        return _slug_to_api_id(slug)

    slug_l = slug.lower()
    slug_api = _slug_to_api_id(slug).lower()

    # Prefer candidate that best matches this card's slug (avoids voxtral mini/transcribe swap)
    def score(c: str) -> tuple:
        cl = c.lower()
        exact = 1 if cl == slug_api or cl == slug_l else 0
        # token overlap with slug (transcribe/tts/mini etc.)
        stoks = set(re.split(r"[-_]", slug_l))
        ctoks = set(re.split(r"[-_]", cl))
        # drop pure digit tokens for family match
        stoks_f = {t for t in stoks if not t.isdigit()}
        ctoks_f = {t for t in ctoks if not t.isdigit()}
        overlap = len(stoks_f & ctoks_f)
        # penalize missing distinctive tokens present in slug
        distinctive = {
            "transcribe",
            "realtime",
            "tts",
            "embed",
            "moderation",
            "ocr",
            "mamba",
        }
        miss = len((stoks_f & distinctive) - ctoks_f)
        extra = len((ctoks_f & distinctive) - stoks_f)
        # prefer open-* only when slug is open/research legacy without better match
        open_pen = 1 if cl.startswith("open-") and not slug_l.startswith("open-") else 0
        return (exact, overlap, -miss, -extra, -open_pen, -len(cl))

    good_sorted = sorted(good, key=score, reverse=True)
    best = good_sorted[0]
    # If best still poorly matches (e.g. shared id across chat+transcribe cards),
    # fall back to slug-derived id when slug has distinctive tokens not in best.
    stoks = set(re.split(r"[-_]", slug_l))
    btoks = set(re.split(r"[-_]", best.lower()))
    distinctive = {"transcribe", "realtime", "tts"}
    if (stoks & distinctive) - btoks:
        return _slug_to_api_id(slug)
    # For chat voxtral-mini card when candidate is shared with transcribe, keep compact id
    if best:
        return best
    return _slug_to_api_id(slug)


def parse_us_date(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.strptime(s, "%m/%d/%Y").replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return None


def pricing_name_key(name: str) -> str:
    """Normalize a display name for pricing-page lookup."""
    return re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()


def is_deprecated(m: dict) -> bool:
    status = str(m.get("status") or "").lower()
    if status in ("deprecated", "retired", "legacy", "discontinued", "eol"):
        return True
    if status in ("ga", "public preview", "preview", "beta", "active", "experimental"):
        return False
    if m.get("deprecation_date"):
        return True
    ret = parse_us_date(m.get("retirement_date"))
    return ret is not None


def has_vision(display: str, model_id: str) -> bool:
    blob = f"{display} {model_id}"
    if NO_VISION_RE.search(blob) and not re.search(r"pixtral|ocr", blob, re.IGNORECASE):
        return False
    return bool(VISION_NAME_RE.search(blob))


def has_reasoning(display: str, model_id: str) -> bool:
    blob = f"{display} {model_id}".lower()
    return "magistral" in blob or "leanstral" in blob


def features_all_unknown(feats: dict) -> bool:
    if not feats:
        return True
    # OCR is polluted by nav chrome in scrape; ignore it
    vals = [v for k, v in feats.items() if k != "OCR"]
    return all(v is None for v in vals)


def _is_specialty(mid: str) -> bool:
    """Specialty models (OCR/transcribe/TTS/moderation) have no context window."""
    low = (mid or "").lower()
    return any(t in low for t in ("ocr", "transcribe", "tts", "moderation"))


def _card_unit_price(model: dict, unit: str) -> float | None:
    """Read a specialty rate only when its unit appears on the model card."""
    text = str(model.get("head_text") or "")
    if unit == "minute":
        pattern = r"\$\s*(\d+(?:\.\d+)?)\s*/\s*Min\b"
    elif unit == "million_characters":
        pattern = r"\$\s*(\d+(?:\.\d+)?)\s*/\s*(?:1\s*)?M\s*Chars\b"
    else:
        raise ValueError(f"unsupported unit: {unit}")
    match = re.search(pattern, text, re.IGNORECASE)
    return float(match.group(1)) if match else None


def build_row(slug: str, m: dict, pricing_page: dict | None = None) -> dict:
    mid = pick_model_id(m, slug)
    display = m.get("h1") or mid
    feats = m.get("features") or {}

    chat = bool(feats.get("Chat Completions"))
    fc = bool(feats.get("Function Calling"))
    json_mode = bool(feats.get("Structured Outputs"))
    fim = bool(feats.get("FIM"))
    emb = bool(feats.get("Embeddings"))
    moderation = bool(feats.get("Moderations"))
    transcription = bool(feats.get("Transcriptions"))
    tts = bool(feats.get("Text to Speech"))

    name_l = display.lower()
    mid_l = mid.lower()

    # modalities
    in_mods: list[str] = []
    out_mods: list[str] = []

    is_tts = tts or "tts" in name_l or "tts" in mid_l
    # Only treat as pure transcription when feature/name says so (not all Voxtral Mini)
    is_transcribe = transcription or "transcribe" in name_l or "transcribe" in mid_l
    is_ocr = ("ocr" in name_l or "ocr" in mid_l) and not chat
    is_embed = emb or "embed" in name_l or "embed" in mid_l
    is_moderation = (
        moderation
        or "moderation" in name_l
        or "moderation" in mid_l
        or "shieldstral" in name_l
        or "shieldstral" in mid_l
    )
    is_voxtral_chat = (
        ("voxtral" in name_l or "voxtral" in mid_l) and not is_tts and not is_transcribe
    )

    # Research / legacy cards often have all feature flags null — default chat LLM
    if features_all_unknown(feats) and not (
        is_embed or is_moderation or is_ocr or is_tts or is_transcribe
    ):
        chat = True
        # coding research models typically support FIM-ish usage; leave fim false unless known
        if "codestral" in name_l or "codestral" in mid_l or "mamba" in name_l:
            fim = True

    card_in_mods = m.get("card_in_mods")
    if card_in_mods is not None:
        # The card's Input icon row states the input modalities directly.
        vision = "image" in card_in_mods
    else:
        vision = has_vision(display, mid)
    if is_ocr:
        vision = True

    if is_embed:
        in_mods = ["text"]
        out_mods = ["text"]
        vision = False
        chat = False
    elif is_moderation and not chat:
        in_mods = ["text"]
        desc_l = (m.get("description") or "").lower()
        if (
            "image" in name_l
            or "image" in mid_l
            or "image" in desc_l
            or "multimodal" in desc_l
        ):
            in_mods.append("image")
            vision = True
        else:
            vision = False
        out_mods = ["text"]
    elif is_tts:
        in_mods = ["text"]
        out_mods = ["audio"]
        chat = False
    elif is_transcribe:
        in_mods = ["audio"]
        out_mods = ["text"]
        chat = False
    elif is_ocr:
        in_mods = ["image"]
        out_mods = ["text"]
        chat = False
    else:
        if card_in_mods is not None:
            in_mods = list(card_in_mods) or ["text"]
        else:
            in_mods = ["text"]
            if vision:
                in_mods.append("image")
            if is_voxtral_chat and "audio" not in in_mods:
                in_mods.append("audio")
        out_mods = ["text"]

    ctx = m.get("ctx_k")
    max_out = m.get("max_out_k")

    # The header-row CONTEXT value is authoritative. A thin scrape (e.g. a
    # version string misread as context) must never inflate a bundled value:
    # only grow ctx when the card has header-row Features (real card) or when
    # there is no bundled value yet. Specialty cards keep ctx=0.
    ctx_tokens = int(float(ctx) * 1000) if ctx else 0
    max_out_tokens = int(float(max_out) * 1000) if max_out else 0

    # Pricing: only token pricing goes into pricing{}; specialty units in extra
    pricing = None
    ip, op = m.get("input_price"), m.get("output_price")
    all_dollar = m.get("allDollar") or []
    specialty_price = is_tts or is_transcribe or is_ocr

    # Voxtral Small cards expose audio $/min + token in/out (3 amounts)
    audio_per_min = None
    if is_voxtral_chat and isinstance(all_dollar, list) and len(all_dollar) >= 3:
        audio_per_min = float(all_dollar[0])
        ip = float(all_dollar[1])
        op = float(all_dollar[2])
    elif (
        is_voxtral_chat
        and ip is not None
        and op is not None
        and float(ip) < 0.01
        and float(op) <= 0.1
    ):
        # Heuristic: very low "input" is audio/min; keep output if second token price missing
        if isinstance(all_dollar, list) and len(all_dollar) >= 2:
            audio_per_min = float(all_dollar[0])
            # if only 2 values, treat as audio + something ambiguous — leave token price unset
            if len(all_dollar) == 2:
                ip, op = None, None
            else:
                ip, op = float(all_dollar[1]), float(all_dollar[2])

    cached_val = m.get("cached_input")
    if pricing_page and not specialty_price:
        page_prices = pricing_page.get(pricing_name_key(display))
        if page_prices:
            if ip is None and page_prices.get("input") is not None:
                ip = float(page_prices["input"])
            if op is None and page_prices.get("output") is not None:
                op = float(page_prices["output"])
            if cached_val is None and page_prices.get("cached") is not None:
                cached_val = page_prices["cached"]

    if not specialty_price and (ip is not None or op is not None):
        pricing = {"currency": "USD"}
        if ip is not None:
            pricing["input_per_1m"] = float(ip)
        if op is not None:
            pricing["output_per_1m"] = float(op)

    extra: dict = {
        "source": m.get("url") or f"https://docs.mistral.ai/models/{slug}",
        "card_slug": slug,
    }
    if cached_val is not None:
        try:
            extra["cached_input_per_1m"] = float(cached_val)
        except (TypeError, ValueError):
            pass
    if m.get("status"):
        extra["status"] = m["status"]
    if m.get("ver"):
        extra["version"] = m["ver"]
    if m.get("date"):
        extra["release_date"] = m["date"]
    if m.get("license"):
        extra["license_badge"] = m["license"]
    if m.get("deprecation_date"):
        extra["deprecation_date"] = m["deprecation_date"]
    if m.get("retirement_date"):
        extra["retirement_date"] = m["retirement_date"]
    if m.get("replacement"):
        extra["replacement"] = m["replacement"]
    if m.get("plusN"):
        extra["alias_count"] = str(m["plusN"])
    if m.get("description"):
        extra["description"] = m["description"]

    # specialty pricing
    if is_transcribe:
        per_min = _card_unit_price(m, "minute")
        if per_min is None and m.get("min_price") is not None:
            per_min = float(m["min_price"])
        if per_min is not None:
            extra["price_per_min"] = per_min
    if audio_per_min is not None:
        extra["audio_price_per_min"] = audio_per_min
    if is_tts:
        # The model card may publish one character-rate (not two token rates).
        per_m_chars = _card_unit_price(m, "million_characters")
        if per_m_chars is None and m.get("chars_price") is not None:
            per_m_chars = float(m["chars_price"])
        if per_m_chars is not None:
            extra["price_per_1m_chars"] = per_m_chars
            extra["tts_price"] = per_m_chars
        elif op is not None:
            extra["tts_price"] = float(op)
        if ip is not None and per_m_chars is None:
            extra["tts_input_price"] = float(ip)
    if is_ocr:
        if ip is not None:
            extra["price_per_m_pages"] = float(ip)
        if op is not None:
            extra["price_per_m_pages_annotation"] = float(op)

    if is_embed:
        extra["supports_embeddings"] = True
    if is_moderation:
        extra["supports_moderation"] = True
    if is_transcribe:
        extra["supports_transcription"] = True
    if is_tts:
        extra["supports_tts"] = True
    if feats.get("Batching"):
        extra["supports_batching"] = True
    if feats.get("Prefix"):
        extra["supports_prefix"] = True
    if feats.get("Agents & Conversations"):
        extra["supports_agents"] = True
    if feats.get("Built-In Tools"):
        extra["supports_built_in_tools"] = True
    if feats.get("Predicted Outputs"):
        extra["supports_predicted_outputs"] = True
    if feats.get("Document QnA"):
        extra["supports_document_qna"] = True
    if feats.get("Annotations - Structured"):
        extra["supports_ocr_annotations"] = True
    if feats.get("BBox Extraction"):
        extra["supports_bbox_extraction"] = True

    reasoning = has_reasoning(display, mid) or m.get("card_reasoning") is True

    lic = (m.get("license") or "").lower()
    if lic == "open":
        license_type = "open"
    elif lic == "labs":
        license_type = "labs"
    else:
        license_type = "api"

    # Transcription is file/batch-only unless the model explicitly supports realtime.
    # Chat and text-to-speech streaming are independent of transcription.
    streaming = bool(chat or is_tts or (is_transcribe and "realtime" in mid_l))

    # aliases: common bare names for current flagship
    alias_map = {
        "mistral-medium-3-5": ["mistral-medium-latest", "mistral-medium"],
        "mistral-small-2603": ["mistral-small-latest", "mistral-small"],
        "mistral-large-2512": ["mistral-large-latest", "mistral-large"],
        "codestral-2508": ["codestral-latest", "codestral"],
        "mistral-embed-2312": ["mistral-embed"],
        "mistral-moderation-2603": ["mistral-moderation-latest", "mistral-moderation"],
        "mistral-ocr-4-0": ["mistral-ocr-latest", "mistral-ocr"],
    }
    chip_aliases: list[str] = []
    for chip in m.get("idChips") or []:
        if (
            isinstance(chip, str)
            and chip != mid
            and chip not in SIDEBAR_JUNK
            and re.fullmatch(r"[a-z][a-z0-9._-]{2,80}", chip)
            and chip not in chip_aliases
        ):
            chip_aliases.append(chip)
    aliases = chip_aliases + [
        a for a in alias_map.get(mid, []) if a not in chip_aliases
    ]

    return {
        "provider": "mistral",
        "model_id": mid,
        "display_name": display,
        "context_window": ctx_tokens,
        "max_output_tokens": max_out_tokens,
        "input_modalities": in_mods,
        "output_modalities": out_mods,
        "supports_function_calling": fc if chat else False,
        "supports_json_mode": json_mode if chat else False,
        "supports_streaming": streaming,
        "supports_vision": vision,
        "supports_reasoning": reasoning,
        "supports_chat_completion": chat,
        "supports_responses_api": False,
        "supports_reasoning_effort": False,
        "supports_thinking_budget": False,
        "supports_anthropic_api": False,
        "supports_google_api": False,
        "supports_fim": fim,
        "tokenizer_name": "",
        "knowledge_cutoff": None,
        "deprecated": is_deprecated(m),
        "aliases": aliases,
        "license_type": license_type,
        "pricing": pricing,
        "extra": extra,
    }


def dedupe_model_ids(rows: list[dict]) -> list[dict]:
    """Ensure unique model_id; on collision use card slug for the later row."""
    seen: dict[str, int] = {}
    out = []
    for r in rows:
        mid = r["model_id"]
        if mid not in seen:
            seen[mid] = 1
            out.append(r)
            continue
        slug = r.get("extra", {}).get("card_slug", "")
        if slug and slug not in seen:
            r["model_id"] = slug
        else:
            r["model_id"] = f"{mid}#{seen[mid]}"
        seen[mid] = seen[mid] + 1
        seen[r["model_id"]] = 1
        print(f"dedupe: {mid} -> {r['model_id']} (slug={slug})", flush=True)
        out.append(r)
    return out


def preserve_specialty_pricing(row: dict, previous: dict) -> dict:
    """Retain any previously published rate omitted by a fresh model scrape."""
    old_extra = previous.get("extra") or {}
    new_extra = row.setdefault("extra", {})
    for key, value in old_extra.items():
        billing_key = "_per_" in key.casefold() or any(
            part in key.casefold()
            for part in ("price", "pricing", "cost", "rate", "billing")
        )
        if billing_key and value is not None and new_extra.get(key) is None:
            new_extra[key] = value
    return row


def main() -> None:
    import subprocess
    import sys

    scrape_script = WORKDIR / "scripts" / "_scrape_mistral.py"
    result = subprocess.run(
        [sys.executable, str(scrape_script)], cwd=WORKDIR, check=False
    )
    if result.returncode != 0:
        raise SystemExit(f"Mistral official scrape failed: {scrape_script}")

    raw = json.loads(SCRAPE.read_text(encoding="utf-8"))
    pricing_raw = raw.get("pricing") or {}
    if not pricing_raw:
        raise SystemExit("Mistral scrape has no pricing-page data; refusing to update")
    pricing_page = {pricing_name_key(k): v for k, v in pricing_raw.items()}
    models = raw.get("models") or {}
    if not models:
        raise SystemExit(f"Mistral scrape returned no models: {SCRAPE}")
    errors = raw.get("errors") or []
    if errors:
        print(f"warning: Mistral scrape had {len(errors)} page errors", flush=True)
    overview = raw.get("overview_slugs") or [
        s for s, m in models.items() if not m.get("is404")
    ]

    # Previously bundled values: the scrape has no header-row context for
    # legacy cards (weights-table "32k" or version-string noise like v26.04
    # must not inflate a real 4096/32000). Keep the larger of scraped vs
    # bundled context, and never drop a bundled token price for a null scrape.
    # Baseline for preservation: git HEAD (last committed good state), not
    # the workdir file — workdir may already carry noise from a previous
    # buggy run (e.g. ctx=2000000 from a version string), which would then
    # self-perpetuate via the merge below.
    prev: dict[str, dict] = {}
    try:
        import subprocess as _sp

        _head = _sp.run(
            ["git", "show", "HEAD:src/llmcapa/data/mistral.json"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(OUT.parents[2]),
        )
        _base = json.loads(_head.stdout) if _head.returncode == 0 else None
        if _base is None:
            raise ValueError("no HEAD data")
        for m in _base.get("models", []):
            prev[m.get("model_id")] = m
    except Exception:  # noqa: BLE001
        try:
            if OUT.exists():
                for m in json.loads(OUT.read_text(encoding="utf-8")).get("models", []):
                    prev[m.get("model_id")] = m
        except Exception:  # noqa: BLE001
            prev = {}

    rows: list[dict] = []
    skipped = []
    for slug in overview:
        m = models.get(slug)
        if not m or m.get("is404"):
            skipped.append(slug)
            continue
        row = build_row(slug, m, pricing_page=pricing_page)
        old = prev.get(row["model_id"])
        if old:
            # Some current model cards omit the Input modality row. In that
            # case build_row() can only use a name heuristic, which may
            # incorrectly clear previously verified image support (for
            # example, Mistral 5 Flash/Nano). Retain the bundled modality and
            # matching capability until the card publishes authoritative data.
            if m.get("card_in_mods") is None:
                old_modalities = old.get("input_modalities")
                if isinstance(old_modalities, list) and old_modalities:
                    row["input_modalities"] = list(old_modalities)
                if isinstance(old.get("supports_vision"), bool):
                    row["supports_vision"] = old["supports_vision"]
            if m.get("card_reasoning") is None:
                old_reasoning = old.get("supports_reasoning")
                if isinstance(old_reasoning, bool):
                    row["supports_reasoning"] = old_reasoning
            old_ctx = old.get("context_window") or 0
            new_ctx = row.get("context_window") or 0
            if new_ctx == 0 and old_ctx:
                # Card has no header-row CONTEXT (retired prototype / OCR stub):
                # keep the bundled value instead of zeroing it.
                row["context_window"] = old_ctx
            elif new_ctx == 2000000 and old_ctx not in (0, 2000000):
                # 2000000 is version-string noise (v26.04 etc.); a real
                # bundled value wins over it, while an explicit 4096 is valid.
                row["context_window"] = old_ctx
            if row.get("pricing") is None and old.get("pricing"):
                row["pricing"] = old["pricing"]
            preserve_specialty_pricing(row, old)
        rows.append(row)

    rows = dedupe_model_ids(rows)

    # stable sort: active first, then by model_id
    rows.sort(key=lambda r: (r["deprecated"], r["model_id"]))

    payload = {"models": rows}
    OUT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if OUT.resolve() != INSTALLED.resolve():
        shutil.copy2(OUT, INSTALLED)

    n = len(rows)
    n_price = sum(1 for r in rows if r.get("pricing"))
    n_dep = sum(1 for r in rows if r.get("deprecated"))
    n_active = n - n_dep
    print(
        f"mistral.json: {n} models (active={n_active}, deprecated={n_dep}, priced={n_price})",
        flush=True,
    )
    print(f"wrote {OUT}", flush=True)
    print(f"copied {INSTALLED}", flush=True)
    if skipped:
        print("skipped:", skipped, flush=True)

    print("--- active ---", flush=True)
    for r in rows:
        if r["deprecated"]:
            continue
        p = r.get("pricing")
        print(
            f"  {r['model_id']:40} ctx={r['context_window']:7} "
            f"price={p} vision={r['supports_vision']} fim={r['supports_fim']} "
            f"chat={r['supports_chat_completion']} reason={r['supports_reasoning']}",
            flush=True,
        )


if __name__ == "__main__":
    main()
