"""Tests for the official mdx.MaaS catalog updater's conservative mapping."""

import importlib.util
from io import BytesIO
from pathlib import Path

UPDATER_PATH = Path(__file__).resolve().parents[1] / "scripts" / "_update_mdx_maas.py"
_SPEC = importlib.util.spec_from_file_location("mdx_maas_updater", UPDATER_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_UPDATER = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_UPDATER)


def test_fetch_model_rows_parses_official_models_page_html(monkeypatch):
    page = """<!doctype html>
<table>
<thead><tr>
<th>モデル名</th><th>即時応答 API</th><th>Batch API</th>
<th>埋め込み API</th><th>最大コンテキスト長（トークン）</th><th>起動待ち ※</th>
</tr></thead>
<tbody>
<tr><td><code>openai/gpt-oss-20b</code></td><td>〇</td><td>〇</td>
<td>-</td><td>131072</td><td>あり</td></tr>
<tr><td><code>Qwen/Qwen3.6-27B-FP8</code></td><td>〇</td><td>〇</td>
<td>-</td><td>29792（モデル本来は262144）</td><td>あり</td></tr>
<tr><td><code>google/embeddinggemma-2</code></td><td>-</td><td>-</td>
<td>〇</td><td>8192</td><td>あり</td></tr>
</tbody></table>
<h2>モデルの説明</h2>
<h3>openai/gpt-oss-20b</h3>
<p>Reasoning model with image input and tool calling.</p>
<p>Maximum context window: 128k.</p>
<h3>Qwen/Qwen3.6-27B-FP8</h3>
<p>Video model with Thinking mode.</p>
</html>"""

    class FakeResponse(BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()

    monkeypatch.setattr(
        _UPDATER, "urlopen", lambda request, timeout: FakeResponse(page.encode())
    )

    rows = _UPDATER._fetch_model_rows()
    assert [row["model_id"] for row in rows] == [
        "openai/gpt-oss-20b",
        "Qwen/Qwen3.6-27B-FP8",
        "google/embeddinggemma-2",
    ]
    assert rows[1]["cold_start"] == "あり"
    assert rows[0]["context_window"] == "131072"
    assert rows[1]["context_window"] == "29792"
    assert "image input and tool calling" in rows[0]["description"]
    assert rows[2]["embedding"] == "〇"
    record = _UPDATER._record(rows[1], "2026-12-01")
    assert record["context_window"] == 29792


def test_record_uses_published_mdx_maas_capabilities():
    record = _UPDATER._record(
        {
            "model_id": "google/gemma-4-31B-it-qat-w4a16-ct",
            "description": "Multimodal model: text/image input and tool calling supported.",
            "immediate": "〇",
            "batch": "〇",
            "cold_start": "",
        },
        "2026-10-06",
    )

    assert record["provider"] == "mdx-maas"
    assert record["supports_chat_completion"] is True
    assert record["supports_responses_api"] is False
    assert record["supports_function_calling"] is True
    assert record["input_modalities"] == ["text", "image"]
    assert record["context_window"] == 0
    assert record["extra"]["api_availability"] == {
        "immediate": True,
        "batch": True,
    }


def test_record_keeps_unpublished_limits_unknown_and_maps_video():
    record = _UPDATER._record(
        {
            "model_id": "Qwen/Qwen3.6-27B-FP8",
            "description": "Multimodal language model; text, image, and video input; Thinking mode.",
            "immediate": "〇",
            "batch": "〇",
            "cold_start": "あり",
        },
        "2026-10-06",
    )

    assert record["context_window"] == 0
    assert record["max_output_tokens"] == 0
    assert record["pricing"] is None
    assert record["supports_reasoning"] is True
    assert record["input_modalities"] == ["text", "image", "video"]
    assert record["extra"]["api_availability"]["may_require_cold_start"] is True


def test_record_extracts_published_128k_context():
    record = _UPDATER._record(
        {
            "model_id": "openai/gpt-oss-20b",
            "description": "Reasoning model with a maximum context window of 128k.",
            "immediate": "〇",
            "batch": "〇",
            "cold_start": "",
        },
        "2026-10-06",
    )

    assert record["context_window"] == 128000
