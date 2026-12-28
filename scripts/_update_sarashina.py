"""Refresh the Sarashina API catalog from its official documentation pages.

The catalog is derived from the docs, not from model tables in this file:
the model roster and RPM limits come from the rate-limits page, display
names and context/input limits from the models page summary table, and the
per-API details (supported models, token ranges, task types, voices, ...)
from each API reference page. Any inconsistency between the pages fails
the refresh instead of silently keeping stale values. Models the docs
list as discontinued keep their previous catalog record, marked
deprecated, with the discontinuation date and successor from the docs.
"""

from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "llmcapa" / "data" / "sarashina.json"
BASE_URL = "https://api.sarashina.ai/v1"
DOCS = {
    "models": "https://docs.sarashina.ai/models",
    "introduction": "https://docs.sarashina.ai/introduction",
    "chat": "https://docs.sarashina.ai/api-reference/chat-completions",
    "embedding": "https://docs.sarashina.ai/api-reference/embeddings",
    "rerank": "https://docs.sarashina.ai/api-reference/rerank",
    "translate": "https://docs.sarashina.ai/api-reference/translate",
    "speech_synthesis": "https://docs.sarashina.ai/api-reference/speech-synthesis",
    "speech_recognition": "https://docs.sarashina.ai/api-reference/speech-recognition",
    "rate_limits": "https://docs.sarashina.ai/rate-limits",
}
# API reference page name -> catalog class for the models it supports.
REFERENCE_PAGES = {
    "chat": "chat",
    "embedding": "embedding",
    "rerank": "rerank",
    "translate": "translate",
    "speech_synthesis": "tts",
    "speech_recognition": "asr",
}
# Endpoint protocol labels per class (the paths themselves are parsed
# from each reference page).
PROTOCOLS = {
    "chat": "openai-compatible",
    "embedding": "sarashina-embeddings",
    "rerank": "sarashina-rerank",
    "translate": "sarashina-translate",
    "tts": "sarashina-speech",
    "asr": "sarashina-transcriptions",
}
_MODEL_ID = re.compile(r"sarashina[0-9][0-9a-z]*(?:[-.][0-9a-z]+)*")
_DISPLAY_ACRONYMS = {"tts": "TTS", "asr": "ASR"}


def _page_text(source: str) -> str:
    """Convert rendered or server-side HTML to searchable plain text."""
    source = re.sub(r"(?is)<(script|style|noscript)\b[^>]*>.*?</\1>", " ", source)
    text = html.unescape(re.sub(r"(?s)<[^>]+>", " ", source))
    return re.sub(r"\s+", " ", text).strip()


def _fetch(url: str) -> str:
    """Fetch rendered documentation text (the docs are client-side rendered)."""
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page(user_agent="llmcapa-sarashina-updater/1.0")
                page.goto(url, wait_until="domcontentloaded", timeout=45_000)
                page.wait_for_function(
                    "document.body && document.body.innerText.length > 200",
                    timeout=30_000,
                )
                return page.locator("body").inner_text(timeout=10_000)
            finally:
                browser.close()
    except Exception as exc:
        raise RuntimeError(
            f"could not fetch official Sarashina documentation: {url}"
        ) from exc


def _display_name(model_id: str) -> str:
    head, *rest = model_id.split("-")
    parts = [head[:1].upper() + head[1:]]
    parts.extend(_DISPLAY_ACRONYMS.get(token, token) for token in rest)
    return " ".join(parts)


def _id_from_display(display: str) -> str:
    return display[:1].lower() + display[1:].replace(" ", "-")


def _model_ids_in(text: str) -> list[str]:
    return list(dict.fromkeys(_MODEL_ID.findall(text)))


def _number(text: str) -> int:
    return int(text.replace(",", ""))


def _parse_rate_limits(text: str) -> dict[str, int]:
    """Model id -> RPM, from the rate-limits page table (the roster)."""
    start = text.rfind("モデルごとの制限値")
    if start < 0:
        raise ValueError("sarashina rate-limits page has no per-model table")
    region = text[start:]
    roster = {
        match.group(1): int(match.group(2))
        for match in re.finditer(
            r"(sarashina[0-9][0-9a-z]*(?:[-.][0-9a-z]+)*)\s+(\d+)\b", region
        )
    }
    if not roster:
        raise ValueError("sarashina rate-limits page lists no models")
    return roster


def _parse_models_table(text: str, model_ids: list[str]) -> dict[str, tuple[int, str]]:
    """Model id -> (limit value, unit) from the models page summary table."""
    start = text.find("主要な用途・特徴")
    end = text.find("対話・生成モデル", start)
    if start < 0 or end < 0:
        raise ValueError("sarashina models page has no summary table")
    region = text[start:end]
    positioned = []
    for model_id in model_ids:
        index = region.find(_display_name(model_id))
        if index < 0:
            raise ValueError(
                f"sarashina models page does not list {_display_name(model_id)}"
            )
        positioned.append((index, model_id))
    positioned.sort()
    limits = [
        (match.group(1), match.group(2))
        for match in re.finditer(r"(\d[\d,]*k|\d[\d,]*)\s*(トークン|文字|秒)", region)
    ]
    if len(limits) != len(positioned):
        raise ValueError(
            "sarashina models page summary table: "
            f"{len(positioned)} models but {len(limits)} limits"
        )
    parsed = {}
    for (_, model_id), (raw, unit) in zip(positioned, limits):
        value = _number(raw.rstrip("k")) * (1000 if raw.endswith("k") else 1)
        parsed[model_id] = (value, unit)
    return parsed


def _model_sections(text: str, displays: list[str]) -> dict[str, str]:
    """Display name -> its detail section on the models page."""
    header = text.find("主要な用途・特徴")
    table_end = text.find("対話・生成モデル", header)
    if header < 0 or table_end < 0:
        raise ValueError("sarashina models page has no summary table")
    starts = {}
    for display in displays:
        index = text.find(display, table_end)
        if index >= 0:
            starts[display] = index
    sections = {}
    for display, start in starts.items():
        later = [index for index in starts.values() if index > start]
        end = min(later) if later else len(text)
        bench = text.find("性能評価・ベンチマーク", start)
        if start < bench < end:
            end = bench
        sections[display] = text[start:end]
    return sections


def _task_types(section: str) -> list[str]:
    index = section.find("Task Type")
    match = re.search(r"([A-Z][A-Z_]{2,}(?:\s*,\s*[A-Z][A-Z_]{2,})+)", section[index:])
    if index < 0 or match is None:
        raise ValueError("sarashina models page section has no Task Type list")
    return [token.strip() for token in match.group(1).split(",")]


def _parse_discontinued(text: str, roster: dict[str, int]) -> list[dict]:
    """Discontinued models from the models page: id, date, successor id."""
    index = text.rfind("提供終了モデル")
    if index < 0:
        return []
    region = text[index : index + 1200]
    roster_displays = sorted(
        (_display_name(model_id) for model_id in roster), key=len, reverse=True
    )
    discontinued = []
    for match in re.finditer(r"(\d{4})年(\d{1,2})月(\d{1,2})日", region):
        tail = region[match.end() : match.end() + 240]
        row = re.search(r"(Sarashina[0-9.]+(?: [A-Za-z]+){1,3}) 提供終了 ", tail)
        if row is None:
            raise ValueError("sarashina discontinued table row cannot be parsed")
        rest = tail[row.end() :]
        successor = next(
            (display for display in roster_displays if rest.startswith(display)),
            None,
        )
        if successor is None:
            raise ValueError("sarashina discontinued successor is not a current model")
        discontinued.append(
            {
                "model_id": _id_from_display(row.group(1)),
                "date": (
                    f"{int(match.group(1)):04d}-{int(match.group(2)):02d}-"
                    f"{int(match.group(3)):02d}"
                ),
                "successor_id": _id_from_display(successor),
            }
        )
    return discontinued


def _parse_reference_page(text: str) -> dict:
    """Endpoint path and supported model ids from an API reference page."""
    endpoint = re.search(r"エンドポイント POST (https://\S+)", text)
    if endpoint is None or not endpoint.group(1).startswith(BASE_URL + "/"):
        raise ValueError("sarashina reference page has no endpoint line")
    index = text.rfind("サポートモデル")
    if index < 0:
        raise ValueError("sarashina reference page has no supported-model list")
    return {
        "path": endpoint.group(1)[len(BASE_URL) :],
        "models": _model_ids_in(text[index : index + 240]),
    }


def _parse_chat_page(text: str) -> dict:
    reference = _parse_reference_page(text)
    thinking = re.search(r"提供している思考モデルは\s*(.*?)\s*(?:のみ|です)", text)
    thinking_ids = _model_ids_in(thinking.group(1)) if thinking is not None else []
    ranges = re.search(
        r"思考モデルでは 1から([\d,]+)、それ以外のモデルでは 1から([\d,]+)", text
    )
    effort = re.search(
        r"思考レベルを制御します。\s*"
        r"((?:low|medium|high)(?:\s*,\s*(?:low|medium|high))*)",
        text,
    )
    formats = re.search(r"出力形式。\s*((?:\"[a-z_]+\"\s*,\s*)*\"[a-z_]+\")", text)
    if not thinking_ids or ranges is None or effort is None or formats is None:
        raise ValueError("sarashina chat page is missing expected details")
    vision_models = [
        model_id
        for model_id in reference["models"]
        if re.search(rf"{re.escape(model_id)}[（(]画像入力に対応", text)
    ]
    return {
        **reference,
        # Keep the first id under the legacy singular key for consumers of
        # older parser results, while retaining the complete current list.
        "thinking_id": thinking_ids[0],
        "thinking_ids": thinking_ids,
        "vision_models": vision_models,
        "max_output_thinking": _number(ranges.group(1)),
        "max_output_standard": _number(ranges.group(2)),
        "reasoning_effort_values": [
            token.strip() for token in effort.group(1).split(",")
        ],
        "response_formats": re.findall(r'"([a-z_]+)"', formats.group(1)),
    }


def _parse_normalized(text: str) -> bool:
    """Embedding normalization, only from an explicit statement in the docs.

    Absence of the negative statement is not evidence of normalization:
    if neither statement is present, fail closed instead of guessing True.
    """
    if "正規化されていません" in text:
        return False
    if "正規化されています" in text:
        return True
    raise ValueError(
        "sarashina embeddings page has no explicit normalization statement"
    )


def _parse_distance_metrics(text: str) -> list[str]:
    """Distance metrics, only from an explicit statement in the docs.

    Absence of the cosine statement is not evidence that no metric is
    documented: fail closed instead of publishing an empty list.
    """
    if "コサイン類似度" in text:
        return ["cosine"]
    raise ValueError("sarashina embeddings page has no explicit distance metric")


def _parse_streaming_supported(text: str, page: str) -> bool:
    """Streaming support, only from an explicit statement in the docs.

    Absence of the negative disclaimer is not evidence of support: if
    neither statement is present, fail closed instead of guessing True.
    """
    if (
        "ストリーム形式のレスポンスは非対応" in text
        or "ストリーム形式のレスポンスには非対応" in text
    ):
        return False
    if (
        "ストリーム形式のレスポンスに対応しています" in text
        or "ストリーム形式のレスポンスには対応しています" in text
        or "ストリーム形式のレスポンスに対応します" in text
        or "ストリーム形式のレスポンスには対応します" in text
    ):
        return True
    raise ValueError(f"sarashina {page} page has no explicit streaming statement")


def _parse_same_language_allowed(text: str) -> bool:
    """Same source/target language, only from an explicit statement.

    Absence of the restriction is not evidence that the combination is
    allowed: if neither statement is present, fail closed.
    """
    if re.search(
        r"同一の言語を指定した場合[^。]{0,60}(?:400|エラー|できません|不可)", text
    ):
        return False
    if (
        "同一の言語を指定できます" in text
        or "同一の言語を指定することもできます" in text
        or "同一の言語も指定できます" in text
    ):
        return True
    raise ValueError("sarashina translate page has no explicit same-language statement")


def _parse_model_parameter_required(text: str) -> bool:
    """Whether a model parameter is required, from an explicit statement.

    Absence of the not-required statement is not evidence that the
    parameter is required: if neither statement is present, fail closed.
    """
    if "モデルの指定は不要" in text:
        return False
    if "モデルの指定が必要" in text or "モデルの指定は必須" in text:
        return True
    raise ValueError(
        "sarashina translate page has no explicit model-parameter statement"
    )


def _parse_embedding_page(text: str) -> dict:
    reference = _parse_reference_page(text)
    input_start = text.rfind("モデルごとの入力形式")
    input_end = text.find("画像の仕様", input_start)
    vector_start = text.rfind("モデルごとのベクトル")
    vector_end = text.find("ベクトルの類似度について", vector_start)
    if min(input_start, input_end, vector_start, vector_end) < 0:
        raise ValueError("sarashina embeddings page is missing model detail tables")
    input_table = text[input_start:input_end]
    vector_table = text[vector_start:vector_end]

    def model_segment(source: str, model_id: str) -> str:
        start = source.find(model_id)
        if start < 0:
            raise ValueError(
                f"sarashina embeddings page is missing details for {model_id}"
            )
        other_starts = [
            source.find(other_id, start + len(model_id))
            for other_id in reference["models"]
            if other_id != model_id
        ]
        end = min((index for index in other_starts if index >= 0), default=len(source))
        return source[start:end]

    model_specs = {}
    for model_id in reference["models"]:
        input_details = model_segment(input_table, model_id)
        token_matches = re.findall(r"([\d,]+)\s*トークン", input_details)
        if not token_matches:
            raise ValueError(
                f"sarashina embeddings page is missing input limit for {model_id}"
            )
        max_items_match = re.search(r"最大([\d,]+)件", input_details)
        if max_items_match is not None:
            max_input_items = _number(max_items_match.group(1))
        elif "1件" in input_details or "リクエストを分けてください" in input_details:
            max_input_items = 1
        else:
            raise ValueError(
                f"sarashina embeddings page is missing batch limit for {model_id}"
            )

        if "画像とテキストの組み合わせ" in input_details or (
            "画像のみ" in input_details and "テキストのみ" in input_details
        ):
            input_modalities = ["text", "image"]
        elif "画像には対応していません" in input_details:
            input_modalities = ["text"]
        else:
            raise ValueError(
                f"sarashina embeddings page is missing input modalities for {model_id}"
            )

        vector_details = model_segment(vector_table, model_id)
        dimensions = re.search(r"\s([\d,]+)\s", vector_details)
        if dimensions is None:
            raise ValueError(
                f"sarashina embeddings page is missing dimensions for {model_id}"
            )
        model_specs[model_id] = {
            "dimensions": _number(dimensions.group(1)),
            "max_input_tokens": _number(token_matches[-1]),
            "max_input_items": max_input_items,
            "input_modalities": input_modalities,
            "normalized": _parse_normalized(vector_details),
            "distance_metrics": _parse_distance_metrics(text),
        }
    return {
        **reference,
        "model_specs": model_specs,
    }


def _parse_rerank_page(text: str) -> dict:
    max_documents = re.search(r"1～(\d+)件の範囲", text)
    pair_tokens = re.search(r"合計([\d,]+)トークン以下", text)
    if max_documents is None or pair_tokens is None:
        raise ValueError("sarashina rerank page is missing expected details")
    return {
        **_parse_reference_page(text),
        "max_documents": int(max_documents.group(1)),
        "pair_tokens": _number(pair_tokens.group(1)),
    }


def _languages(text: str, label: str) -> list[str]:
    match = re.search(
        label + r"の文章の言語を指定します。\s*"
        r"([a-z]{2})\s*（[^）]*）\s*または\s*([a-z]{2})\s*（",
        text,
    )
    if match is None:
        raise ValueError(f"sarashina translate page is missing {label} languages")
    return [match.group(1), match.group(2)]


def _parse_translate_page(text: str) -> dict:
    input_limit = re.search(r"上限文字数は([\d,]+)文字", text)
    if input_limit is None:
        raise ValueError("sarashina translate page is missing the input limit")
    return {
        **_parse_reference_page(text),
        "input_limit": _number(input_limit.group(1)),
        "source_languages": _languages(text, "翻訳前"),
        "target_languages": _languages(text, "翻訳後"),
        "same_language_allowed": _parse_same_language_allowed(text),
        "model_parameter_required": _parse_model_parameter_required(text),
        "streaming_supported": _parse_streaming_supported(text, "translate"),
    }


def _parse_input_limit_unit(text: str) -> str:
    """TTS input counting unit, only from an explicit statement in the docs.

    Absence of the code-point statement is not evidence that the input
    is counted in characters: if neither statement is present, fail closed.
    """
    if "コードポイント単位でカウント" in text:
        return "unicode_code_points"
    if "文字単位でカウント" in text or "文字としてカウント" in text:
        return "characters"
    raise ValueError(
        "sarashina speech-synthesis page has no explicit input counting unit"
    )


def _parse_tts_page(text: str) -> dict:
    voice_lists = [
        list(
            dict.fromkeys(
                re.findall(r"ja_[fm]_\d", text[match.start() : match.start() + 300])
            )
        )
        for match in re.finditer("音声一覧", text)
    ]
    voices = max(voice_lists, key=len, default=[])
    formats = re.search(
        r"出力音声の形式。\s*"
        r"((?:wav|pcm|flac|mp3|opus)(?:\s*、\s*(?:wav|pcm|flac|mp3|opus))*)",
        text,
    )
    speed = re.search(r"発話速度（倍率）。\s*([\d.]+) 以上 ([\d.]+) 以下", text)
    input_range = re.search(r"(\d+)文字以上、最大(\d+)文字", text)
    if not voices or formats is None or speed is None or input_range is None:
        raise ValueError("sarashina speech-synthesis page is missing details")
    return {
        **_parse_reference_page(text),
        "voices": voices,
        "response_formats": [token.strip() for token in formats.group(1).split("、")],
        "speed_range": [float(speed.group(1)), float(speed.group(2))],
        "input_min": int(input_range.group(1)),
        "input_limit": int(input_range.group(2)),
        "input_limit_unit": _parse_input_limit_unit(text),
    }


def _parse_asr_page(text: str) -> dict:
    formats = re.search(
        r"レスポンス形式。\s*"
        r"((?:json|text|verbose_json)(?:\s*、\s*(?:json|text|verbose_json))*)",
        text,
    )
    sample_rate = re.search(r"サンプリングレート\s*[:：]\s*([\d,]+)\s*Hz", text)
    duration = re.search(r"長さ\s*[:：]\s*([\d.]+)秒以上\s*([\d.]+)秒以下", text)
    channels = re.search(r"（(\d)ch）", text)
    if formats is None or sample_rate is None or duration is None:
        raise ValueError("sarashina speech-recognition page is missing details")
    return {
        **_parse_reference_page(text),
        "response_formats": [token.strip() for token in formats.group(1).split("、")],
        "sample_rate_hz": _number(sample_rate.group(1)),
        "min_duration_seconds": float(duration.group(1)),
        "max_duration_seconds": float(duration.group(2)),
        "channels": int(channels.group(1)) if channels else None,
        "streaming_supported": _parse_streaming_supported(text, "speech-recognition"),
    }


_PAGE_PARSERS = {
    "chat": _parse_chat_page,
    "embedding": _parse_embedding_page,
    "rerank": _parse_rerank_page,
    "translate": _parse_translate_page,
    "speech_synthesis": _parse_tts_page,
    "speech_recognition": _parse_asr_page,
}


def parse_docs(pages: dict[str, str]) -> dict:
    """Parse and cross-check every official docs page. Fails closed."""
    texts = {name: _page_text(pages.get(name, "")) for name in DOCS}
    if "bearer" not in texts["introduction"].casefold():
        raise ValueError("sarashina introduction page does not document bearer auth")
    roster = _parse_rate_limits(texts["rate_limits"])
    limits = _parse_models_table(texts["models"], list(roster))
    displays = {model_id: _display_name(model_id) for model_id in roster}
    sections = _model_sections(texts["models"], list(displays.values()))
    references = {name: _PAGE_PARSERS[name](texts[name]) for name in REFERENCE_PAGES}
    classes: dict[str, str] = {}
    for page_name, class_name in REFERENCE_PAGES.items():
        for model_id in references[page_name]["models"]:
            if model_id in classes:
                raise ValueError(f"sarashina model {model_id} is supported by two APIs")
            classes[model_id] = class_name
    if set(classes) != set(roster):
        raise ValueError(
            "sarashina docs disagree on the model roster: "
            f"rate limits {sorted(roster)} vs API pages {sorted(classes)}"
        )
    chat = references["chat"]
    thinking_ids = chat.get("thinking_ids", [chat["thinking_id"]])
    if not thinking_ids or not set(thinking_ids) <= set(chat["models"]):
        raise ValueError("sarashina thinking models are not all chat models")
    if not set(chat.get("vision_models", ())) <= set(chat["models"]):
        raise ValueError("sarashina vision models are not all chat models")
    # The guard (moderation-only) model is identified only by an
    # explicit moderation statement in its detail section. Absence of
    # that statement is not evidence that every chat model is
    # general-purpose: if the role cannot be established for exactly
    # one chat model, fail closed instead of publishing the guard as
    # a general chat model.
    guard_candidates = [
        model_id
        for model_id in chat["models"]
        if "モデレーション" in sections.get(displays[model_id], "")
    ]
    if len(guard_candidates) != 1:
        raise ValueError(
            "sarashina models page does not identify exactly one "
            "guard (moderation) model"
        )
    guard_id = guard_candidates[0]
    by_class = {class_name: [] for class_name in PROTOCOLS}
    for model_id, class_name in classes.items():
        by_class[class_name].append(model_id)
    embedding = references["embedding"]
    embedding_ids = by_class["embedding"]
    embedding_specs = embedding.get("model_specs", {})
    if set(embedding_specs) != set(embedding_ids):
        raise ValueError("sarashina embeddings API models lack per-model specifications")
    embedding_task_types: dict[str, list[str]] = {}
    for model_id in embedding_ids:
        spec = embedding_specs[model_id]
        if spec["max_input_tokens"] != limits[model_id][0]:
            raise ValueError(
                f"sarashina embedding token limit disagrees across pages for {model_id}"
            )
        embedding_task_types[model_id] = _task_types(sections[displays[model_id]])
    rerank = references["rerank"]
    if rerank["pair_tokens"] != limits[by_class["rerank"][0]][0]:
        raise ValueError("sarashina rerank token limit disagrees across pages")
    translate = references["translate"]
    if translate["input_limit"] != limits[by_class["translate"][0]][0]:
        raise ValueError("sarashina translate input limit disagrees across pages")
    tts = references["speech_synthesis"]
    if tts["input_limit"] != limits[by_class["tts"][0]][0]:
        raise ValueError("sarashina TTS input limit disagrees across pages")
    asr = references["speech_recognition"]
    if asr["max_duration_seconds"] != limits[by_class["asr"][0]][0]:
        raise ValueError("sarashina ASR duration limit disagrees across pages")
    codes = sorted(
        {
            int(code)
            for code in re.findall(r"\(T(\d+)\)", sections.get(displays[guard_id], ""))
        }
    )
    guard_categories = [f"T{code}" for code in codes]
    if not guard_categories:
        raise ValueError(
            "sarashina models page lists no moderation categories "
            "for the guard model"
        )
    return {
        "roster": roster,
        "limits": limits,
        "displays": displays,
        "classes": classes,
        "by_class": by_class,
        "sections": sections,
        "references": references,
        "guard_id": guard_id,
        "guard_categories": guard_categories,
        "embedding_task_types_by_model": embedding_task_types,
        "embedding_task_types": embedding_task_types[embedding_ids[0]],
        "rerank_task_types": _task_types(sections[displays[by_class["rerank"][0]]]),
        "discontinued": _parse_discontinued(texts["models"], roster),
    }


def discontinued_models(pages: dict[str, str]) -> list[dict]:
    """Models the docs list as discontinued (id, date, successor id)."""
    texts = {name: _page_text(pages.get(name, "")) for name in DOCS}
    roster = _parse_rate_limits(texts["rate_limits"])
    return _parse_discontinued(texts["models"], roster)


def _endpoint(path: str, protocol: str, source: str) -> dict:
    return {
        "base_url": BASE_URL,
        "path": path,
        "protocol": protocol,
        "auth": "bearer",
        "source": source,
    }


def _base_model(
    model_id: str,
    *,
    display_name: str,
    context_window: int,
    max_output_tokens: int,
    input_modalities: list[str],
    output_modalities: list[str],
    endpoint: dict,
    source_pages: list[str],
    checked_at: str,
    supports_chat_completion: bool = False,
    supports_streaming: bool = False,
    supports_reasoning_effort: bool = False,
    supports_function_calling: bool | None = False,
    supports_json_mode: bool | None = False,
    supports_json_schema: bool | None = False,
    supports_reasoning: bool | None = False,
    supports_vision: bool = False,
    rpm: int | None = None,
    extra: dict | None = None,
    embedding: dict | None = None,
    rerank: dict | None = None,
) -> dict:
    model_extra = {
        "service": "Sarashina API",
        "developer": "SB Intuitions",
        "source": DOCS["models"],
        "official_source_checked_at": checked_at,
        "official_sources": list(dict.fromkeys([DOCS["introduction"], *source_pages])),
        "endpoints": [endpoint],
        "pricing_status": "zero_jpy_user_confirmed",
        "pricing_source": "user_confirmation",
        "pricing_note": "The user confirmed that Sarashina API usage costs JPY 0; official docs do not publish a numeric price table.",
    }
    if rpm is not None:
        model_extra["requests_per_minute"] = rpm
    model_extra.update(extra or {})
    model = {
        "provider": "sarashina",
        "model_id": model_id,
        "display_name": display_name,
        "context_window": context_window,
        "max_output_tokens": max_output_tokens,
        "input_modalities": input_modalities,
        "output_modalities": output_modalities,
        "supports_function_calling": supports_function_calling,
        "supports_json_mode": supports_json_mode,
        "supports_json_schema": supports_json_schema,
        "supports_streaming": supports_streaming,
        "supports_vision": supports_vision,
        "supports_reasoning": supports_reasoning,
        "supports_chat_completion": supports_chat_completion,
        "supports_responses_api": False,
        "supports_reasoning_effort": supports_reasoning_effort,
        "supports_thinking_budget": False,
        "supports_thinking_level": False,
        "supports_anthropic_api": False,
        "supports_google_api": False,
        "supports_fim": False,
        "tokenizer_name": "",
        "knowledge_cutoff": None,
        "deprecated": False,
        "aliases": [],
        "license_type": "api",
        "pricing": {"input_per_1m": 0.0, "output_per_1m": 0.0, "currency": "JPY"},
        "extra": model_extra,
    }
    if embedding is not None:
        model["embedding"] = embedding
    if rerank is not None:
        model["rerank"] = rerank
    return model


def _sources(docs: dict, *page_names: str) -> list[str]:
    return [DOCS["models"], *(DOCS[name] for name in page_names), DOCS["rate_limits"]]


def _chat_model(docs: dict, model_id: str, checked_at: str) -> dict:
    chat = docs["references"]["chat"]
    thinking = model_id in chat.get("thinking_ids", [chat["thinking_id"]])
    vision = model_id in chat.get("vision_models", [])
    guard = model_id == docs["guard_id"]
    max_output = (
        chat["max_output_thinking"] if thinking else chat["max_output_standard"]
    )
    extra = {
        "api_max_completion_tokens": max_output,
        "supported_response_formats": chat["response_formats"],
        "compatibility_note": "OpenAI Chat Completions subset; undocumented parameters are ignored.",
    }
    if thinking:
        extra["reasoning_effort_values"] = chat["reasoning_effort_values"]
    if guard:
        extra = {
            "api_max_completion_tokens": max_output,
            "model_class": "moderation",
            "moderation_categories": docs["guard_categories"],
            "generates_free_form_text": False,
        }
    return _base_model(
        model_id,
        display_name=docs["displays"][model_id],
        context_window=docs["limits"][model_id][0],
        max_output_tokens=max_output,
        input_modalities=["text", "image"] if vision else ["text"],
        output_modalities=["text"],
        endpoint=_endpoint(chat["path"], PROTOCOLS["chat"], DOCS["chat"]),
        source_pages=_sources(docs, "chat"),
        checked_at=checked_at,
        supports_chat_completion=True,
        supports_streaming=True,
        supports_reasoning=thinking,
        supports_reasoning_effort=thinking,
        supports_vision=vision,
        supports_function_calling=not guard,
        supports_json_mode=None if guard else True,
        supports_json_schema=None if guard else True,
        rpm=docs["roster"][model_id],
        extra=extra,
    )


def _embedding_model(docs: dict, model_id: str, checked_at: str) -> dict:
    page = docs["references"]["embedding"]
    spec = page["model_specs"][model_id]
    context = docs["limits"][model_id][0]
    extra = {
        "max_input_items_per_request": spec["max_input_items"],
        "task_types": docs["embedding_task_types_by_model"][model_id],
    }
    if spec["input_modalities"] == ["text"]:
        extra["max_input_texts_per_request"] = spec["max_input_items"]
    return _base_model(
        model_id,
        display_name=docs["displays"][model_id],
        context_window=context,
        max_output_tokens=0,
        input_modalities=spec["input_modalities"],
        output_modalities=["embedding"],
        supports_vision="image" in spec["input_modalities"],
        endpoint=_endpoint(page["path"], PROTOCOLS["embedding"], DOCS["embedding"]),
        source_pages=_sources(docs, "embedding"),
        checked_at=checked_at,
        rpm=docs["roster"][model_id],
        extra=extra,
        embedding={
            "embedding": True,
            "dimensions": spec["dimensions"],
            "max_input_tokens": spec["max_input_tokens"],
            "max_input_items": spec["max_input_items"],
            "output_formats": ["float"],
            "normalized": spec["normalized"],
            "distance_metrics": spec["distance_metrics"],
            "source_url": DOCS["embedding"],
            "checked_at": checked_at,
            "status": "documented",
        },
    )


def _rerank_model(docs: dict, model_id: str, checked_at: str) -> dict:
    page = docs["references"]["rerank"]
    return _base_model(
        model_id,
        display_name=docs["displays"][model_id],
        context_window=docs["limits"][model_id][0],
        max_output_tokens=0,
        input_modalities=["text"],
        output_modalities=["rerank"],
        endpoint=_endpoint(page["path"], PROTOCOLS["rerank"], DOCS["rerank"]),
        source_pages=_sources(docs, "rerank"),
        checked_at=checked_at,
        rpm=docs["roster"][model_id],
        extra={
            "max_query_document_pair_tokens": page["pair_tokens"],
            "task_types": docs["rerank_task_types"],
            "customize_requires_query_instruction": True,
            "top_n_filtering_supported": False,
        },
        rerank={
            "rerank": True,
            "max_documents": page["max_documents"],
            "returns_scores": True,
            "returns_documents": False,
            "score_range": [0.0, 1.0],
            "source_url": DOCS["rerank"],
            "checked_at": checked_at,
            "status": "documented",
        },
    )


def _translate_model(docs: dict, model_id: str, checked_at: str) -> dict:
    page = docs["references"]["translate"]
    return _base_model(
        model_id,
        display_name=docs["displays"][model_id],
        context_window=0,
        max_output_tokens=0,
        input_modalities=["text"],
        output_modalities=["text"],
        endpoint=_endpoint(page["path"], PROTOCOLS["translate"], DOCS["translate"]),
        source_pages=_sources(docs, "translate"),
        checked_at=checked_at,
        supports_streaming=page["streaming_supported"],
        rpm=docs["roster"][model_id],
        extra={
            "model_parameter_required": page["model_parameter_required"],
            "input_limit": page["input_limit"],
            "input_limit_unit": "unicode_code_points",
            "source_language_values": page["source_languages"],
            "target_language_values": page["target_languages"],
            "same_source_and_target_language_allowed": page["same_language_allowed"],
            "streaming_supported": page["streaming_supported"],
        },
    )


def _tts_model(docs: dict, model_id: str, checked_at: str) -> dict:
    page = docs["references"]["speech_synthesis"]
    model = _base_model(
        model_id,
        display_name=docs["displays"][model_id],
        context_window=0,
        max_output_tokens=0,
        input_modalities=["text"],
        output_modalities=["audio"],
        endpoint=_endpoint(page["path"], PROTOCOLS["tts"], DOCS["speech_synthesis"]),
        source_pages=_sources(docs, "speech_synthesis"),
        checked_at=checked_at,
        rpm=docs["roster"][model_id],
        extra={
            "input_limit": page["input_limit"],
            "input_min": page["input_min"],
            "input_limit_unit": page["input_limit_unit"],
            "voice_values": page["voices"],
            "response_format_values": page["response_formats"],
            "speed_range": page["speed_range"],
        },
    )
    model["supports_audio_output"] = True
    return model


def _asr_model(docs: dict, model_id: str, checked_at: str) -> dict:
    page = docs["references"]["speech_recognition"]
    model = _base_model(
        model_id,
        display_name=docs["displays"][model_id],
        context_window=0,
        max_output_tokens=0,
        input_modalities=["audio"],
        output_modalities=["text"],
        endpoint=_endpoint(page["path"], PROTOCOLS["asr"], DOCS["speech_recognition"]),
        source_pages=_sources(docs, "speech_recognition"),
        checked_at=checked_at,
        supports_streaming=page["streaming_supported"],
        rpm=docs["roster"][model_id],
        extra={
            "input_format": "wav",
            "input_sample_rate_hz": page["sample_rate_hz"],
            "input_channels": page["channels"],
            "min_duration_seconds": page["min_duration_seconds"],
            "max_duration_seconds": page["max_duration_seconds"],
            "response_format_values": page["response_formats"],
            "streaming_supported": page["streaming_supported"],
        },
    )
    model["supports_audio_input"] = True
    return model


_BUILDERS = {
    "chat": _chat_model,
    "embedding": _embedding_model,
    "rerank": _rerank_model,
    "translate": _translate_model,
    "tts": _tts_model,
    "asr": _asr_model,
}


def catalog_from_docs(pages: dict[str, str], checked_at: str | None = None) -> dict:
    """Build the catalog by deriving every value from the docs pages."""
    docs = parse_docs(pages)
    checked_at = checked_at or datetime.now(timezone.utc).date().isoformat()
    models = [
        _BUILDERS[class_name](docs, model_id, checked_at)
        for model_id, class_name in docs["classes"].items()
    ]
    return {"models": sorted(models, key=lambda model: model["model_id"])}


def main() -> None:
    pages = {name: _fetch(url) for name, url in DOCS.items()}
    checked_at = datetime.now(timezone.utc).date().isoformat()
    payload = catalog_from_docs(pages, checked_at=checked_at)
    previous = {}
    if OUT.exists():
        previous = {
            model.get("model_id"): model
            for model in json.loads(OUT.read_text(encoding="utf-8")).get("models", [])
        }
    for model in payload["models"]:
        old = previous.get(model["model_id"], {})
        old_extra = old.get("extra") or {}
        model["extra"] = {**old_extra, **model["extra"]}
    for entry in discontinued_models(pages):
        old = previous.get(entry["model_id"])
        if old is None:
            print(
                f"sarashina: discontinued {entry['model_id']} has no previous "
                "record to retain"
            )
            continue
        retained = json.loads(json.dumps(old))
        retained["deprecated"] = True
        retained["extra"] = {
            **(retained.get("extra") or {}),
            "discontinued_on": entry["date"],
            "successor_model_id": entry["successor_id"],
            "official_source_checked_at": checked_at,
        }
        payload["models"].append(retained)
    payload["models"].sort(key=lambda model: model["model_id"])

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8", newline="\r\n") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    print(f"sarashina.json: {len(payload['models'])} models updated; pricing=JPY 0")


if __name__ == "__main__":
    main()
