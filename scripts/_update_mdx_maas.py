"""Refresh the mdx.MaaS model catalog from its official public model page.

Capability fields are populated only when the model page or the official Chat
Completions API docs provide evidence; unpublished limits and prices remain unset.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "src" / "llmcapa" / "data" / "mdx-maas.json"
MODEL_LIST_SOURCE = "https://maas.mdx1.jp/models.html"
MODEL_LIST_PAGE = MODEL_LIST_SOURCE
SERVICE_SOURCE = "https://maas.mdx1.jp/"
API_SOURCE = (
    "https://github.com/mdx-jp/mdx-maas-docs/blob/main/"
    "chat_completions_api_document.md"
)
API_BASE_URL = "https://api.maas.mdx1.jp/v1"


def _available(value: str) -> bool:
    return value.strip().lower() in {"〇", "○", "◯", "yes", "true", "available"}


class _ModelListPageParser(HTMLParser):
    """Extract the published availability table and each model description."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self.descriptions: dict[str, str] = {}
        self._table: list[list[str]] | None = None
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._heading: list[str] | None = None
        self._current_model: str | None = None
        self._description_parts: list[str] | None = None
        self._capture_description = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            self._table = []
        elif tag == "tr" and self._table is not None:
            self._row = []
        elif tag in {"th", "td"} and self._row is not None:
            self._cell = []
        elif tag == "h3":
            self._heading = []
        elif (
            tag == "p"
            and self._current_model
            and self._table is None
            and self._current_model not in self.descriptions
        ):
            self._description_parts = []
            self._capture_description = True

    def handle_endtag(self, tag: str) -> None:
        if tag in {"th", "td"} and self._cell is not None:
            if self._row is not None:
                self._row.append("".join(self._cell).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._table is not None:
                self._table.append(self._row)
            self._row = None
        elif tag == "table" and self._table is not None:
            self.tables.append(self._table)
            self._table = None
        elif tag == "p" and self._capture_description:
            assert self._description_parts is not None
            assert self._current_model is not None
            description = re.sub(
                r"\s+", " ", " ".join(self._description_parts)
            ).strip()
            self.descriptions[self._current_model] = description
            self._description_parts = None
            self._capture_description = False
        elif tag == "h3" and self._heading is not None:
            model_id = "".join(self._heading).strip()
            self._current_model = model_id or None
            self._heading = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)
        elif self._heading is not None:
            self._heading.append(data)
        elif self._capture_description and self._description_parts is not None:
            self._description_parts.append(data)


def _published_context_window(value: str) -> int:
    """Read the deployed limit (the first number) from the official table."""
    match = re.search(r"\d[\d,]*", value)
    return int(match.group().replace(",", "")) if match else 0


def _fetch_model_rows() -> list[dict[str, str]]:
    request = Request(
        MODEL_LIST_SOURCE,
        headers={"User-Agent": "llmcapa-mdx-maas-catalog-updater/1.0"},
    )
    with urlopen(request, timeout=60) as response:
        text = response.read(2_000_000).decode("utf-8")

    parser = _ModelListPageParser()
    parser.feed(text)
    required = {
        "モデル名",
        "即時応答 API",
        "Batch API",
        "埋め込み API",
        "最大コンテキスト長（トークン）",
        "起動待ち ※",
    }
    table = next(
        (
            candidate
            for candidate in parser.tables
            if candidate and required.issubset(set(candidate[0]))
        ),
        None,
    )
    if table is None:
        raise ValueError("The official mdx.MaaS model page has no expected model table")

    header = table[0]
    indexes = {name: header.index(name) for name in required}

    result: list[dict[str, str]] = []
    for row in table[1:]:
        if len(row) <= max(indexes.values()):
            continue
        model_id = row[indexes["モデル名"]].strip()
        if not model_id:
            continue
        result.append(
            {
                "model_id": model_id,
                "description": parser.descriptions.get(model_id, ""),
                "immediate": row[indexes["即時応答 API"]].strip(),
                "batch": row[indexes["Batch API"]].strip(),
                "embedding": row[indexes["埋め込み API"]].strip(),
                "context_window": str(
                    _published_context_window(
                        row[indexes["最大コンテキスト長（トークン）"]]
                    )
                ),
                "cold_start": row[indexes["起動待ち ※"]].strip(),
            }
        )
    return result


def _record(row: dict[str, str], checked_at: str) -> dict[str, object]:
    model_id = row["model_id"]
    description = row["description"]
    immediate = _available(row["immediate"])
    batch = _available(row["batch"])
    description_lower = description.lower()

    input_modalities = ["text"]
    if "画像" in description or "image" in description_lower:
        input_modalities.append("image")
    if "動画" in description or "video" in description_lower:
        input_modalities.append("video")

    reasoning = any(
        marker in description_lower for marker in ("推論", "thinking", "reasoning")
    )
    function_calling = any(
        marker in description_lower
        for marker in ("ツール呼び出し", "tool calling", "function calling")
    )
    published_context_window = row.get("context_window", "")
    context_window = (
        int(published_context_window)
        if isinstance(published_context_window, str)
        and published_context_window.isdigit()
        and int(published_context_window) > 0
        else (
            128000
            if re.search(r"(?<![a-z0-9])128\s*k(?![a-z0-9])", description_lower)
            else 0
        )
    )

    api_availability: dict[str, object] = {
        "immediate": immediate,
        "batch": batch,
    }
    if row["cold_start"] in {"あり", "有", "yes", "true"}:
        api_availability["may_require_cold_start"] = True

    extra: dict[str, object] = {
        "official_source": SERVICE_SOURCE,
        "official_model_list_source": MODEL_LIST_PAGE,
        "official_api_source": API_SOURCE,
        "official_catalog_checked_at": checked_at,
        "protocol": "openai-compatible",
        "api_base_url": API_BASE_URL,
        "supported_endpoints": ["/v1/chat/completions"],
        "api_availability": api_availability,
        "description": description,
    }
    if context_window:
        extra["context_window_basis"] = "mdx-MaaS official model list"
    else:
        extra["context_window_note"] = (
            "The mdx-MaaS model list does not publish a deployment-specific limit."
        )

    return {
        "provider": "mdx-maas",
        "model_id": model_id,
        "display_name": model_id,
        "context_window": context_window,
        "max_output_tokens": 0,
        "input_modalities": input_modalities,
        "output_modalities": ["text"],
        "supports_function_calling": function_calling,
        "supports_json_mode": None,
        "supports_streaming": immediate,
        "supports_vision": "image" in input_modalities,
        "supports_reasoning": reasoning,
        "supports_chat_completion": immediate,
        "supports_responses_api": False,
        "supports_reasoning_effort": False,
        "supports_thinking_budget": False,
        "supports_anthropic_api": False,
        "supports_google_api": False,
        "supports_fim": False,
        "tokenizer_name": "",
        "knowledge_cutoff": None,
        "deprecated": False,
        "aliases": [],
        "license_type": "api",
        "pricing": None,
        "extra": extra,
    }


def main() -> None:
    checked_at = datetime.now(timezone.utc).date().isoformat()
    rows = _fetch_model_rows()
    models = [
        _record(row, checked_at)
        for row in rows
        if _available(row["immediate"]) or _available(row["batch"])
    ]
    payload = {"models": models}
    OUTPUT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Wrote {len(models)} mdx.MaaS model records to {OUTPUT}")


if __name__ == "__main__":
    main()
