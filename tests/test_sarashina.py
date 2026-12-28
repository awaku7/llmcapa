from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import _update_all_providers
import _update_sarashina

import llmcapa

CURRENT_MODELS = {
    "sarashina3.2-mini-thinking",
    "sarashina3.2v-nano-thinking",
    "sarashina3-nano",
    "sarashina3-guard",
    "sarashina3-embedding",
    "sarashina3.2v-embedding",
    "sarashina3-rerank",
    "sarashina3.2-translate",
    "sarashina3.2-tts",
    "sarashina3.2-asr",
}
CURRENT_DOC_MODELS = CURRENT_MODELS


def test_sarashina_catalog_is_registered_with_documented_capabilities() -> None:
    assert "sarashina" in llmcapa.providers()
    models = llmcapa.list_models(provider="sarashina")
    assert {model.model_id for model in models} == CURRENT_MODELS
    assert all(model.provider == "sarashina" for model in models)
    assert all(
        model.pricing
        == {
            "input_per_1m": 0.0,
            "output_per_1m": 0.0,
            "currency": "JPY",
        }
        for model in models
    )

    mini = llmcapa.get("sarashina3-nano", provider="sarashina")
    assert mini.context_window == 128_000
    assert mini.max_output_tokens == 8_000
    assert mini.supports_chat_completion is True
    assert mini.supports_function_calling is True
    assert mini.supports_json_schema is True
    assert mini.extra["endpoints"][0]["path"] == "/chat/completions"
    assert mini.extra["requests_per_minute"] == 120
    guard = llmcapa.get("sarashina3-guard", provider="sarashina")
    assert guard.extra["requests_per_minute"] == 120
    assert guard.extra["moderation_categories"] == [f"T{i}" for i in range(1, 13)]

    thinking = llmcapa.get("sarashina3.2-mini-thinking", provider="sarashina")
    assert thinking.display_name == "Sarashina3.2 mini thinking"
    assert thinking.context_window == 128_000
    assert thinking.max_output_tokens == 32_768
    assert thinking.supports_reasoning is True
    assert thinking.supports_reasoning_effort is True
    assert thinking.supports_function_calling is True
    assert thinking.extra["reasoning_effort_values"] == ["low", "medium", "high"]
    assert thinking.extra["requests_per_minute"] == 60

    vision_thinking = llmcapa.get("sarashina3.2v-nano-thinking", provider="sarashina")
    assert vision_thinking.context_window == 32_000
    assert vision_thinking.max_output_tokens == 32_768
    assert vision_thinking.input_modalities == ["text", "image"]
    assert vision_thinking.supports_vision is True
    assert vision_thinking.supports_reasoning is True
    assert vision_thinking.supports_reasoning_effort is True
    assert vision_thinking.extra["requests_per_minute"] == 60

    embedding = llmcapa.get("sarashina3-embedding", provider="sarashina")
    assert embedding.embedding.dimensions == 1_536
    assert embedding.embedding.max_input_tokens == 8_000
    assert embedding.embedding.normalized is False
    assert "RETRIEVAL_QUERY" in embedding.extra["task_types"]

    rerank = llmcapa.get("sarashina3-rerank", provider="sarashina")
    assert rerank.rerank.max_documents == 20
    assert rerank.rerank.score_range == (0.0, 1.0)
    assert rerank.extra["top_n_filtering_supported"] is False

    translate = llmcapa.get("sarashina3.2-translate", provider="sarashina")
    assert translate.display_name == "Sarashina3.2 translate"
    assert translate.supports_chat_completion is False
    assert translate.supports_streaming is False
    assert translate.extra["input_limit"] == 5_000
    assert translate.extra["source_language_values"] == ["ja", "en"]
    assert translate.extra["requests_per_minute"] == 60

    tts = llmcapa.get("sarashina3.2-tts", provider="sarashina")
    assert tts.display_name == "Sarashina3.2 TTS"
    assert tts.output_modalities == ["audio"]
    assert tts.extra["endpoints"][0]["path"] == "/audio/speech"
    assert tts.extra["requests_per_minute"] == 30
    assert tts.extra["input_limit"] == 700
    assert tts.extra["voice_values"] == ["ja_f_1", "ja_f_2", "ja_m_1"]
    assert tts.extra["response_format_values"] == [
        "wav",
        "pcm",
        "flac",
        "mp3",
        "opus",
    ]

    asr = llmcapa.get("sarashina3.2-asr", provider="sarashina")
    assert asr.display_name == "Sarashina3.2 ASR"
    assert asr.input_modalities == ["audio"]
    assert asr.extra["endpoints"][0]["path"] == "/audio/transcriptions"
    assert asr.extra["requests_per_minute"] == 60
    assert asr.extra["max_duration_seconds"] == 60.0
    assert asr.extra["response_format_values"] == ["json", "text", "verbose_json"]

    translate = llmcapa.get("sarashina3.2-translate", provider="sarashina")
    assert translate.supports_chat_completion is False
    assert translate.supports_streaming is False
    assert translate.extra["input_limit"] == 5_000
    assert translate.extra["source_language_values"] == ["ja", "en"]
    assert translate.extra["requests_per_minute"] == 60


def test_sarashina_discontinued_mini_is_not_in_catalog() -> None:
    # Discontinued (deprecated) models are removed from the catalogs.
    with pytest.raises(llmcapa.ModelNotFoundError):
        llmcapa.get("sarashina3-mini", provider="sarashina")


def _fixture_pages() -> dict[str, str]:
    models = """
モデル一覧 Sarashina API が提供する Sarashina3 シリーズのガイドです。
モデル名 主要な用途・特徴 コンテキスト長 / 入力上限
Sarashina3.2 mini thinking 思考モデル。複雑な推論タスクに対応 128k トークン
Sarashina3.2v nano thinking 画像を読み取れる高速・軽量な思考マルチモーダルモデル 32k トークン
Sarashina3 nano 高速・軽量な対話・抽出モデル 128k トークン
Sarashina3 guard 入力テキストの安全性を判定するモデレーション専用モデル 64k トークン
Sarashina3 embedding 日本語の文脈理解に特化したベクトル化モデル 8,000 トークン
Sarashina3.2v embedding テキストと画像をベクトル化するマルチモーダルモデル 1つの入力につき 8,000 トークン
Sarashina3 rerank 日本語の文脈理解に特化したリランキングモデル 8,000 トークン（クエリ＋最長文書の合計）
Sarashina3.2 translate 翻訳特化モデル 5,000 文字
Sarashina3.2 TTS 音声合成モデル 700 文字
Sarashina3.2 ASR 音声認識モデル 60 秒
対話・生成モデル
Sarashina3.2 mini thinking 思考（Thinking）プロセスを経て応答を生成する思考モデルです。
Sarashina3.2v nano thinking 画像とテキストを入力として受け取り、テキストを出力する思考モデルです。
Sarashina3 nano 高速・軽量な対話モデルです。
タスク特化型モデル
Sarashina3 guard 入力テキストの安全性を判定するモデレーション専用モデルです。
有害カテゴリ一覧 暴言(T1)、差別(T2)、有害表現(T3)
Sarashina3 embedding テキストをベクトル（1536次元）に変換するモデルです。
7つの Task Type 最適化 : RETRIEVAL_DOCUMENT , RETRIEVAL_QUERY , QUESTION_ANSWERING , FACT_VERIFICATION , SEMANTIC_SIMILARITY , CLASSIFICATION , CLUSTERING から選択できます。
Sarashina3.2v embedding テキストと画像をベクトル（2560次元）に変換するモデルです。
7つの Task Type 最適化 : RETRIEVAL_DOCUMENT , RETRIEVAL_QUERY , QUESTION_ANSWERING , FACT_VERIFICATION , SEMANTIC_SIMILARITY , CLASSIFICATION , CLUSTERING から選択できます。
Sarashina3 rerank クエリと文書の関連度スコアを計算するモデルです。
5つの Task Type 最適化 : GENERAL_RETRIEVAL , GENERAL_QA , NEWS_RETRIEVAL , SEMANTIC_SIMILARITY , CUSTOMIZE から選択できます。
Sarashina3.2 translate 高精度な日英および英日翻訳に特化した専用モデルです。
音声モデル
Sarashina3.2 TTS 日本語テキストを入力として音声を生成するモデルです。
Sarashina3.2 ASR 日本語音声を入力としてテキストへ変換するモデルです。
性能評価・ベンチマーク 各モデルのベンチマーク評価結果はモデル性能ページにまとめています。
提供終了モデル 提供終了日 モデル分類 モデル名 状態 後継モデル
2026年11月27日 対話・生成 Sarashina3 mini 提供終了 Sarashina3.2 mini thinking
"""
    return {
        "models": models,
        "introduction": "Bearer <redacted> key authentication",
        "chat": """
エンドポイント POST https://api.sarashina.ai/v1/chat/completions
サポートモデル sarashina3.2-mini-thinking sarashina3.2v-nano-thinking（画像入力に対応） sarashina3-nano sarashina3-guard
リクエストパラメータ
max_completion_tokens integer 8000 / 32768 – 思考モデルでは 1から32768、それ以外のモデルでは 1から8000 の範囲の値を指定してください。
reasoning_effort string – – 思考モデルで思考レベルを制御します。 low , medium , high のいずれかを指定してください。
※現時点で提供している思考モデルは sarashina3.2-mini-thinking と sarashina3.2v-nano-thinking です。
Response Format オブジェクト type string ✅ 出力形式。 "text" , "json_object" , "json_schema" のいずれか（デフォルトは "text" ）
""",
        "embedding": """
エンドポイント POST https://api.sarashina.ai/v1/embeddings
サポートモデル sarashina3-embedding sarashina3.2v-embedding リクエストパラメータ
モデルごとの入力形式
sarashina3-embedding テキスト1件を文字列で指定します。配列と画像には対応していません。複数のテキストを処理する場合はリクエストを分けてください。8,000トークン
sarashina3.2v-embedding 文字列、構造化入力、またはそれらの配列を指定します。テキストのみ、画像のみ、画像とテキストの組み合わせに対応しています。1つの入力につき8,000トークン
なお、sarashina3.2v-embedding では input 配列で最大64件の入力をまとめてベクトル化できます。sarashina3-embedding では配列による一括指定に対応していません。
画像の仕様
モデルごとのベクトル
sarashina3-embedding 1536 正規化されていません（ノルムは 1 ではありません）
sarashina3.2v-embedding 2560 L2 正規化されています（ノルムは 1 です）
ベクトルの類似度について 類似度の計算にはコサイン類似度を使用してください。
""",
        "rerank": """
エンドポイント POST https://api.sarashina.ai/v1/rerank
サポートモデル sarashina3-rerank リクエストパラメータ
documents array of string – ✅ 件数は1～20件の範囲で指定してください。クエリと各文書の組み合わせごとに、合計8,000トークン以下 である必要があります。
""",
        "translate": """
エンドポイント POST https://api.sarashina.ai/v1/translate
サポートモデル Translate APIではモデルの指定は不要です（ model パラメータを指定した場合、その値は無視されます）。以下のモデルが利用されます。 sarashina3.2-translate 注意 本モデルはストリーム形式のレスポンスは非対応です。
text string – ✅ 翻訳対象のテキストを表します。上限文字数は5,000文字です。
source_lang string – ✅ 翻訳前の文章の言語を指定します。 ja （日本語）または en （英語）のみ指定可能です。
target_lang string – ✅ 翻訳後の文章の言語を指定します。 ja （日本語）または en （英語）のみ指定可能です。
言語指定のルール source_lang と target_lang に同一の言語を指定した場合も 400 Bad Request を返却します。
""",
        "speech_synthesis": """
エンドポイント POST https://api.sarashina.ai/v1/audio/speech
サポートモデル sarashina3.2-tts
音声一覧 voice 説明 ja_f_1 日本語 女性音声 1 ja_f_2 日本語 女性音声 2 ja_m_1 日本語 男性音声 1
input string – ✅ 音声に変換するテキスト。2文字以上、最大700文字。
response_format string wav – 出力音声の形式。 wav 、 pcm 、 flac 、 mp3 、 opus のいずれかを指定してください。
speed float 1.0 – 発話速度（倍率）。 0.25 以上 4.0 以下の値を指定してください。
上限文字数 : 700文字。全角・半角に関わらず、Unicode コードポイント単位でカウントします。
""",
        "speech_recognition": """
エンドポイント POST https://api.sarashina.ai/v1/audio/transcriptions
サポートモデル sarashina3.2-asr 注意 本APIはストリーム形式のレスポンスには非対応です。
形式 : RIFF/WAVE（WAV） エンコード : リニアPCM・16bit チャンネル : モノラル（1ch） サンプリングレート : 16,000 Hz 長さ : 0.1秒以上60秒以下
response_format string json – レスポンス形式。 json 、 text 、 verbose_json のいずれかを指定します。
""",
        "rate_limits": """
レート制限 制限値 モデルごとの制限値
モデル 1分あたりの最大リクエスト数（RPM）
sarashina3.2-mini-thinking 60
sarashina3.2v-nano-thinking 60
sarashina3-nano 120
sarashina3-guard 120
sarashina3-embedding 120
sarashina3.2v-embedding 120
sarashina3-rerank 60
sarashina3.2-translate 60
sarashina3.2-tts 30
sarashina3.2-asr 60
本制限は1秒ごとのリクエスト数ではなく、60秒間の累計リクエスト数に基づいて判定されます。
""",
    }


def test_sarashina_updater_derives_catalog_from_docs() -> None:
    pages = _fixture_pages()
    catalog = _update_sarashina.catalog_from_docs(pages, checked_at="2026-10-14")
    models = {model["model_id"]: model for model in catalog["models"]}
    assert set(models) == CURRENT_DOC_MODELS
    assert all(
        model["pricing"]
        == {"input_per_1m": 0.0, "output_per_1m": 0.0, "currency": "JPY"}
        for model in models.values()
    )
    assert catalog["models"][0]["extra"]["official_source_checked_at"] == "2026-10-14"

    thinking = models["sarashina3.2-mini-thinking"]
    assert thinking["context_window"] == 128_000
    assert thinking["max_output_tokens"] == 32_768
    assert thinking["supports_reasoning_effort"] is True
    assert thinking["extra"]["reasoning_effort_values"] == [
        "low",
        "medium",
        "high",
    ]
    assert thinking["extra"]["requests_per_minute"] == 60
    assert thinking["extra"]["supported_response_formats"] == [
        "text",
        "json_object",
        "json_schema",
    ]

    guard = models["sarashina3-guard"]
    assert guard["context_window"] == 64_000
    assert guard["supports_function_calling"] is False
    assert guard["extra"]["moderation_categories"] == ["T1", "T2", "T3"]

    embedding = models["sarashina3-embedding"]
    assert embedding["embedding"]["dimensions"] == 1_536
    assert embedding["embedding"]["normalized"] is False
    assert embedding["extra"]["task_types"][1] == "RETRIEVAL_QUERY"
    assert embedding["input_modalities"] == ["text"]
    assert embedding["embedding"]["max_input_items"] == 1

    image_embedding = models["sarashina3.2v-embedding"]
    assert image_embedding["embedding"]["dimensions"] == 2_560
    assert image_embedding["embedding"]["max_input_tokens"] == 8_000
    assert image_embedding["embedding"]["max_input_items"] == 64
    assert image_embedding["embedding"]["normalized"] is True
    assert image_embedding["input_modalities"] == ["text", "image"]
    assert image_embedding["supports_vision"] is True
    assert "RETRIEVAL_QUERY" in image_embedding["extra"]["task_types"]

    rerank = models["sarashina3-rerank"]
    assert rerank["rerank"]["max_documents"] == 20
    assert rerank["extra"]["task_types"][-1] == "CUSTOMIZE"

    translate = models["sarashina3.2-translate"]
    assert translate["extra"]["input_limit"] == 5_000
    assert translate["extra"]["requests_per_minute"] == 60
    assert translate["extra"]["model_parameter_required"] is False
    assert translate["extra"]["same_source_and_target_language_allowed"] is False

    tts = models["sarashina3.2-tts"]
    assert tts["extra"]["endpoints"][0]["path"] == "/audio/speech"
    assert tts["extra"]["voice_values"] == ["ja_f_1", "ja_f_2", "ja_m_1"]
    assert tts["extra"]["speed_range"] == [0.25, 4.0]
    assert tts["extra"]["requests_per_minute"] == 30

    asr = models["sarashina3.2-asr"]
    assert asr["extra"]["endpoints"][0]["path"] == "/audio/transcriptions"
    assert asr["extra"]["input_sample_rate_hz"] == 16_000
    assert asr["extra"]["max_duration_seconds"] == 60.0
    assert asr["supports_streaming"] is False

    assert _update_sarashina.discontinued_models(pages) == [
        {
            "model_id": "sarashina3-mini",
            "date": "2026-11-27",
            "successor_id": "sarashina3.2-mini-thinking",
        }
    ]


def test_sarashina_updater_fails_closed_when_docs_disagree() -> None:
    pages = _fixture_pages()
    pages["rate_limits"] = pages["rate_limits"].replace("sarashina3.2-asr 60\n", "")
    pages["models"] = pages["models"].replace(
        "Sarashina3.2 ASR 音声認識モデル 60 秒\n", ""
    )
    with pytest.raises(ValueError, match="roster"):
        _update_sarashina.catalog_from_docs(pages, checked_at="2026-10-14")

    pages = _fixture_pages()
    pages["rerank"] = "model information only"
    with pytest.raises(ValueError, match="rerank|endpoint"):
        _update_sarashina.catalog_from_docs(pages, checked_at="2026-10-14")


def test_sarashina_embedding_normalized_requires_explicit_statement() -> None:
    # The documented negative statement yields False.
    pages = _fixture_pages()
    catalog = _update_sarashina.catalog_from_docs(pages, checked_at="2026-10-14")
    models = {model["model_id"]: model for model in catalog["models"]}
    assert models["sarashina3-embedding"]["embedding"]["normalized"] is False

    # An explicit affirmative statement yields True.
    pages = _fixture_pages()
    pages["embedding"] = pages["embedding"].replace(
        "正規化されていません（ノルムは 1 ではありません）",
        "正規化されています（ノルムは 1 です）",
    )
    catalog = _update_sarashina.catalog_from_docs(pages, checked_at="2026-10-14")
    models = {model["model_id"]: model for model in catalog["models"]}
    assert models["sarashina3-embedding"]["embedding"]["normalized"] is True

    # No statement at all must fail closed, not silently become True.
    pages = _fixture_pages()
    pages["embedding"] = pages["embedding"].replace(
        "sarashina3-embedding 1536 正規化されていません（ノルムは 1 ではありません）",
        "sarashina3-embedding 1536",
    )
    with pytest.raises(ValueError, match="normalization"):
        _update_sarashina.catalog_from_docs(pages, checked_at="2026-10-14")


def test_sarashina_translate_language_parser_accepts_tight_japanese_punctuation() -> (
    None
):
    assert _update_sarashina._languages(
        "翻訳前の文章の言語を指定します。ja（日本語）または en（英語）",
        "翻訳前",
    ) == ["ja", "en"]


def test_sarashina_asr_parser_accepts_tight_colon_spacing() -> None:
    page = """
エンドポイント POST https://api.sarashina.ai/v1/audio/transcriptions
サポートモデル sarashina3.2-asr
形式: RIFF/WAVE（WAV） チャンネル: モノラル（1ch）
サンプリングレート: 16,000 Hz 長さ: 0.1秒以上60秒以下
response_format string json – レスポンス形式。json、text、verbose_json のいずれかを指定します。
本APIはストリーム形式のレスポンスには非対応です。
"""
    parsed = _update_sarashina._parse_asr_page(_update_sarashina._page_text(page))
    assert parsed["sample_rate_hz"] == 16_000
    assert parsed["min_duration_seconds"] == 0.1
    assert parsed["max_duration_seconds"] == 60.0
    assert parsed["channels"] == 1


def test_sarashina_capability_flags_require_explicit_statements() -> None:
    # The documented negative statements yield False.
    pages = _fixture_pages()
    catalog = _update_sarashina.catalog_from_docs(pages, checked_at="2026-10-14")
    models = {model["model_id"]: model for model in catalog["models"]}
    translate = models["sarashina3.2-translate"]
    assert translate["supports_streaming"] is False
    assert translate["extra"]["streaming_supported"] is False
    assert translate["extra"]["same_source_and_target_language_allowed"] is False
    assert translate["extra"]["model_parameter_required"] is False
    asr = models["sarashina3.2-asr"]
    assert asr["supports_streaming"] is False
    assert asr["extra"]["streaming_supported"] is False

    # Removing the translate streaming disclaimer must fail closed,
    # not silently become True.
    pages = _fixture_pages()
    pages["translate"] = pages["translate"].replace(
        "注意 本モデルはストリーム形式のレスポンスは非対応です。", ""
    )
    with pytest.raises(ValueError, match="streaming"):
        _update_sarashina.catalog_from_docs(pages, checked_at="2026-10-14")

    # An explicit affirmative streaming statement yields True.
    pages = _fixture_pages()
    pages["translate"] = pages["translate"].replace(
        "ストリーム形式のレスポンスは非対応です",
        "ストリーム形式のレスポンスに対応しています",
    )
    catalog = _update_sarashina.catalog_from_docs(pages, checked_at="2026-10-14")
    models = {model["model_id"]: model for model in catalog["models"]}
    assert models["sarashina3.2-translate"]["supports_streaming"] is True

    # Removing the ASR streaming disclaimer must fail closed too.
    pages = _fixture_pages()
    pages["speech_recognition"] = pages["speech_recognition"].replace(
        "注意 本APIはストリーム形式のレスポンスには非対応です。", ""
    )
    with pytest.raises(ValueError, match="streaming"):
        _update_sarashina.catalog_from_docs(pages, checked_at="2026-10-14")

    # An explicit affirmative ASR streaming statement yields True.
    pages = _fixture_pages()
    pages["speech_recognition"] = pages["speech_recognition"].replace(
        "ストリーム形式のレスポンスには非対応です",
        "ストリーム形式のレスポンスには対応しています",
    )
    catalog = _update_sarashina.catalog_from_docs(pages, checked_at="2026-10-14")
    models = {model["model_id"]: model for model in catalog["models"]}
    assert models["sarashina3.2-asr"]["supports_streaming"] is True

    # Removing the same-language restriction must fail closed,
    # not silently become allowed.
    pages = _fixture_pages()
    pages["translate"] = pages["translate"].replace(
        "言語指定のルール source_lang と target_lang に同一の言語を指定した場合も "
        "400 Bad Request を返却します。",
        "",
    )
    with pytest.raises(ValueError, match="same-language"):
        _update_sarashina.catalog_from_docs(pages, checked_at="2026-10-14")

    # An explicit statement that the same language may be specified
    # yields True.
    pages = _fixture_pages()
    pages["translate"] = pages["translate"].replace(
        "同一の言語を指定した場合も 400 Bad Request を返却します。",
        "同一の言語を指定できます。",
    )
    catalog = _update_sarashina.catalog_from_docs(pages, checked_at="2026-10-14")
    models = {model["model_id"]: model for model in catalog["models"]}
    assert (
        models["sarashina3.2-translate"]["extra"][
            "same_source_and_target_language_allowed"
        ]
        is True
    )

    # Removing the model-parameter statement must fail closed too.
    pages = _fixture_pages()
    pages["translate"] = pages["translate"].replace("モデルの指定は不要です", "")
    with pytest.raises(ValueError, match="model-parameter"):
        _update_sarashina.catalog_from_docs(pages, checked_at="2026-10-14")


def test_sarashina_derived_fields_require_explicit_statements() -> None:
    # Removing the embedding distance-metric statement must fail closed,
    # not silently publish an empty metric list.
    pages = _fixture_pages()
    pages["embedding"] = pages["embedding"].replace(
        "類似度の計算にはコサイン類似度を使用してください。", ""
    )
    with pytest.raises(ValueError, match="distance metric"):
        _update_sarashina.catalog_from_docs(pages, checked_at="2026-10-14")

    # Removing the TTS counting-unit statement must fail closed,
    # not silently publish "characters".
    pages = _fixture_pages()
    pages["speech_synthesis"] = pages["speech_synthesis"].replace(
        "全角・半角に関わらず、Unicode コードポイント単位でカウントします。", ""
    )
    with pytest.raises(ValueError, match="counting unit"):
        _update_sarashina.catalog_from_docs(pages, checked_at="2026-10-14")


def test_sarashina_guard_role_requires_explicit_statement() -> None:
    # The documented moderation statement identifies the guard model.
    pages = _fixture_pages()
    catalog = _update_sarashina.catalog_from_docs(pages, checked_at="2026-10-14")
    models = {model["model_id"]: model for model in catalog["models"]}
    guard = models["sarashina3-guard"]
    assert guard["supports_function_calling"] is False
    assert guard["supports_json_mode"] is None
    assert guard["supports_json_schema"] is None
    assert guard["extra"]["model_class"] == "moderation"
    assert guard["extra"]["moderation_categories"] == ["T1", "T2", "T3"]

    # Rewording the guard detail section so it no longer mentions
    # moderation must fail closed, not silently publish the guard as
    # a general-purpose chat model.
    pages = _fixture_pages()
    pages["models"] = pages["models"].replace(
        "モデレーション専用モデルです", "専用モデルです"
    )
    with pytest.raises(ValueError, match="guard"):
        _update_sarashina.catalog_from_docs(pages, checked_at="2026-10-14")

    # Removing the guard's moderation categories must fail closed
    # too, not silently publish an empty category list.
    pages = _fixture_pages()
    pages["models"] = pages["models"].replace(
        "有害カテゴリ一覧 暴言(T1)、差別(T2)、有害表現(T3)", "有害カテゴリ一覧"
    )
    with pytest.raises(ValueError, match="moderation categories"):
        _update_sarashina.catalog_from_docs(pages, checked_at="2026-10-14")


def test_sarashina_fetch_reads_rendered_page_text(monkeypatch) -> None:
    url = "https://docs.sarashina.ai/models"
    calls = []

    class FakeLocator:
        def inner_text(self, **kwargs):
            calls.append(("inner_text", kwargs))
            return "rendered official Sarashina model details"

    class FakePage:
        def goto(self, target, **kwargs):
            calls.append(("goto", target, kwargs))

        def wait_for_function(self, expression, **kwargs):
            calls.append(("wait", expression, kwargs))

        def locator(self, selector):
            calls.append(("locator", selector))
            return FakeLocator()

    class FakeBrowser:
        def new_page(self, **kwargs):
            calls.append(("new_page", kwargs))
            return FakePage()

        def close(self):
            calls.append(("close",))

    class FakePlaywright:
        chromium = type(
            "FakeChromium",
            (),
            {"launch": staticmethod(lambda **kwargs: FakeBrowser())},
        )()

    class FakeManager:
        def __enter__(self):
            return FakePlaywright()

        def __exit__(self, *_exc):
            pass

    monkeypatch.setattr(_update_sarashina, "sync_playwright", FakeManager)

    assert _update_sarashina._fetch(url) == "rendered official Sarashina model details"
    assert any(call[0] == "goto" and call[1] == url for call in calls)
    assert ("locator", "body") in calls
    assert ("close",) in calls


def test_sarashina_provider_updater_is_registered() -> None:
    assert _update_all_providers.PROVIDER_SCRIPTS["sarashina"] == "_update_sarashina.py"
    assert (ROOT / "scripts" / "_update_sarashina.py").is_file()


def test_sarashina_translate_keeps_character_limit_and_zero_jpy_pricing() -> None:
    translate = llmcapa.get("sarashina3.2-translate", provider="sarashina")
    assert translate.context_window == 0
    assert translate.pricing == {
        "input_per_1m": 0.0,
        "output_per_1m": 0.0,
        "currency": "JPY",
    }
    assert translate.extra["input_limit_unit"] == "unicode_code_points"
    assert translate.extra["pricing_source"] == "user_confirmation"
