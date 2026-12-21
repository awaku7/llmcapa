# 開発者ガイド

このドキュメントでは、`llmcapa` ライブラリの開発、拡張、およびメンテナンス方法について説明します。

______________________________________________________________________

## プロジェクト構成

```
llmcapa/
├── pyproject.toml          # ビルド設定 (Hatchling / PEP 621)
├── LICENSE                 # Apache License 2.0
├── README.md               # ユーザー向けドキュメント（英語）
├── README.ja.md            # ユーザー向けドキュメント（日本語）
├── DEVELOP.md              # 開発者ガイド（英語）
├── DEVELOP.ja.md           # 開発者ガイド（日本語）
├── src/llmcapa/
│   ├── __init__.py         # 公開APIのエントリーポイント
│   ├── models.py           # 機能データクラスと機能評価
│   ├── specialized_capabilities.py  # document / embedding / rerank / spatial / decision レコード
│   ├── registry.py         # インメモリレジストリ、ロード、およびOpenRouter/HuggingFace取得
│   ├── cli.py              # コマンドラインインターフェース
│   ├── tokenizer.py        # トークンカウント（オフライン、プロバイダー別）
│   └── data/               # 同梱されているオフライン機能データ (JSON)
│       ├── __init__.py
│       ├── openai.json
│       ├── anthropic.json
│       └── ...             # プロバイダーごとのカタログ（70件超）。集約ファイルを含む
├── scripts/                # プロバイダー別の更新・スクレイプ・後処理スクリプト
│   ├── _update_*.py        # 公式ソースから各プロバイダーを更新
│   ├── _scrape_*.py        # 公式ページのスクレイピング
│   └── _*_postprocess.py   # audio / video / image / structured 補正
├── docs/                   # 仕様・スクレイピングノート
└── tests/                  # ユニットテスト (pytest)
    ├── test_registry.py
    ├── test_cache.py
    ├── test_advanced.py
    ├── test_cli.py
    ├── test_computer_use.py
    ├── test_audio_capability.py
    ├── test_video_capability.py
    ├── test_image_capability.py
    ├── test_decision_capability.py
    └── test_specialized_capability.py
```

______________________________________________________________________

## 設計思想

1. **オフラインファースト**: コア機能データはJSONファイルとして同梱します。`get()` / `search()` はネットワーク通信せず、miss時にも自動取得しません。GitHub公開カタログの取得は `fetch_github_catalog` の明示呼び出し時のみです。取得データは書き込み可能なら同梱JSONを更新し、更新前ファイルを `~/.llmcapa/github_catalog_backups` に保存します。`write_bundled=False` または書き込み不可の場合、取得結果は現在のレジストリ内のみです。永続ユーザーカタログoverrideは作成も起動時読込もしません。GitHubダウンロードキャッシュも明示取得のためだけに利用し、起動時の上書きには使いません。
1. **実行時依存関係ゼロ**: ライブラリはPython標準ライブラリのみで動作する必要があります。外部パッケージ（`pytest` や `build` など）は、開発およびテスト専用です。
1. **不変性とパフォーマンス**: `Capability` データクラスは `frozen=True` です。機能チェック時の冗長な計算を避けるため、評価結果はメモ化（内部キャッシュ）されます。

______________________________________________________________________

______________________________________________________________________

## リージョン提供情報

リージョン情報は、各プロバイダーのカタログ JSON のレコードに `regions` として直接記録します。リージョンはクラウドのリージョン名だけで記録し、サービスが使える国の一覧（Gemini API / AI Studio の提供国など）は入れません。Vertex AI と Bedrock はモデル別に登録し、直接利用可能な location と multi-region endpoint、Bedrock のクロスリージョン推論プロファイルのソースリージョンを区別します。各レコードには公式 `source_url` と確認日 `checked_at` を記録してください。プロバイダーの更新スクリプトは既存レコードを土台に作り直すため、手で登録した `regions` は更新後も引き継がれます。

Bedrock と Vertex AI のリージョン情報は、公式ドキュメントページから `scripts/_region_capability_postprocess.py` で取り込めます（パーサーは `scripts/_scrape_amazon_regions.py` と `scripts/_scrape_vertex_regions.py`）。

Azure Foundry のリージョン情報も同じ後処理で取り込めます（パーサーは `scripts/_scrape_azure_regions.py`、出典は Microsoft Learn の「Region availability for Foundry Models sold by Azure」）。Azure のカタログはモデル名ごとのレコードなので、記録するリージョンは公式ページに載る全バージョン・全デプロイ種別（Global Standard、Data Zone Standard、Standard/Regional、プロビジョニング系、バッチ系）の和集合です。そのリージョンでどのデプロイ種別が使えるかは出典ページで確認してください。

```bash
python scripts/_region_capability_postprocess.py
```

リージョン情報を変更したら、同梱 SQLite スナップショットを再生成して検証します。

```bash
python scripts/build_catalog_db.py
python scripts/build_catalog_db.py --check
```

## プロバイダーエイリアスと正規化

`get()`、`list_models()`、`search()` は、ルックアップ前にプロバイダー名を正規化し、エイリアスを解決します。

### 正規化

1. 小文字化
1. 区切り文字 `_. \t` を `-` に統一（例: `azure_openai` → `azure-openai`、`X AI` → `x-ai`）

### 組み込みエイリアス（`Registry._provider_aliases`）

| 正規プロバイダー名 | 受け付けるエイリアス |
|---|---|
| `deepseek` | `deepseek-ai` |
| `meta` | `meta-llama` |
| `mistral` | `mistralai` |
| `xai` | `x-ai`, `grok` |
| `anthropic` | `claude` |
| `openai` | `open-ai` |
| `google` | `google-ai`, `gemini` |
| `vertex-ai` | `vertexai` |
| `azure-openai` | `azure` |
| `zhipu` | `zai`, `z-ai` |
| `moonshotai` | `moonshot`, `kimi` |
| `amazon` | `bedrock`, `aws-bedrock`, `aws` |
| `xiaomi` | `mimo` |
| `huggingface` | `hf` |
| `qwen` | `alibaba`, `dashscope` |
| `lmstudio` | `lm-studio`, `lm_studio` |
| `vllm` | `v-llm` |
| `together` | `together-ai`, `togethercomputer` |
| `vercel` | `vercel-ai-gateway`, `vercel-gateway`, `ai-gateway` |
| `modellix` | `modellix-ai` |
| `mdx-maas` | `mdx`, `mdxmaas`（`mdx.MaaS` は `mdx-maas` に正規化） |
| `cloudflare-workers-ai` | `cloudflare`, `workers-ai` |
| `llama-cpp` | `llama`, `llama_cpp` |

例:

```python
import llmcapa

# いずれも同じプロバイダーカタログに解決される
llmcapa.list_models(provider="grok")
llmcapa.list_models(provider="x-ai")
llmcapa.list_models(provider="xai")

llmcapa.get("claude-sonnet-4", provider="claude")   # → anthropic
llmcapa.search("gpt-4o", provider="azure")          # → azure-openai
```

新しいエイリアスを追加する場合は `src/llmcapa/registry.py` の `_provider_aliases` を更新し、`tests/test_registry.py` にテストを追加してください。

`vllm`、`lmstudio`、`llama-cpp` はHugging Faceモデルのローカル推論バックエンドとして扱います。各カタログはHugging Faceのモデルスナップショットから全pipeline taskのモデルを検索対象にし、vLLMとLM StudioについてはResponses API・構造化出力などサーバー固有のAPI機能を、該当する生成タスクのレコードに上書きします。これはモデル個別のツール利用や、任意のモデルが任意のバックエンド・バージョン・GPUで実行できる保証ではありません。既定エンドポイント例はvLLMが `http://localhost:8000/v1`、LM Studioが `http://localhost:1234/v1` です。

LM StudioのResponses APIは `previous_response_id` によるステートフルなフォローアップに対応します（[公式ドキュメント](https://lmstudio.ai/docs/developer/openai-compat/responses)）。

`ollama` はOllamaの公式モデルライブラリを基にした別カタログです。OllamaのOpenAI互換Responses APIはv0.13.3で追加され、非ステートフル（`previous_response_id` / conversation stateなし）です。対応するチャットモデルにはResponses APIのバックエンド機能を記録し、埋め込みモデルなどには適用しません。構造化出力はAPI対応を記録しますが、実際の対応はモデルに依存します。

### `search(provider=None)`

- `provider` は **任意**（0.4.0 以降）。
- 省略時は flat な `_models` ではなく `list_models` / `_by_provider` 経由で全プロバイダーを走査するため、複数プロバイダーに存在する同一 model id も保持されます。
- 指定時は `list_models` / `get` と同じエイリアス・正規化パスを使います。

`meta/muse-spark-1.3` のようなルート修飾 ID は `openrouter` カタログに属します。ネイティブカタログは集約側のルートプレフィックスをエイリアスとして追加しません。ただしネイティブプロバイダー自身の名前空間にスラッシュを含むことはあります（例: Novita の `baichuan/baichuan-m2-32b`）。OpenRouter のルートを検索する場合は `provider="openrouter"` を指定してください。

## カタログ更新スクリプトの方針

プロバイダーのカタログ更新は、プロバイダーごとの公式ソースを使う個別スクリプトで行います。全プロバイダーをOpenRouterのデータで一括置換するスクリプトは使用しません。個別の更新スクリプトがあるプロバイダーは、次のディスパッチャーで一覧・実行できます。`--provider` は1プロバイダーだけを実行し、全カタログに触る後処理は自動実行しません。

HTTPリクエストの作成、タイムアウト、上限付きレスポンス読み取り、テキストデコードは `scripts/provider_updates/_http.py` に、UTF-8 JSONの読み書きと整形は `scripts/provider_updates/_catalog_io.py` にまとめます。HTTP応答の検証やプロバイダー固有の解析・マージ処理は、各更新スクリプトに残します。

```bash
python scripts/_update_all_providers.py --list
python scripts/_update_all_providers.py --provider openai
```

`--list` に `no updater` と表示されるカタログは、公式ソースを確認できる個別更新スクリプトがまだありません。別プロバイダーやOpenRouterのデータで代用せず、未対応として扱います。

ネイティブプロバイダーのカタログは、レコード取得に OpenRouter を使ってはなりません。OpenRouter API から構築するのは `openrouter.json` だけです（`scripts/_update_openrouter.py`）。他の `scripts/_update_*.py` は公式ドキュメントページまたは公式モデル API を直接解析します。`scripts/openrouter_providers/` 配下のシムは歴史的参照用であり、現役の更新スクリプトから import してはなりません。

`src/llmcapa/data/*.json` の全プロバイダーカタログは、意味内容を変えずにコンパクトなUTF-8 JSON（インデントなし、末尾改行あり）で保存します。更新時に全ファイルを pretty-print して空白でサイズを膨らませないでください。新しいメンバーやデフォルト値は、公式根拠とスキーマ上の必要性がある場合だけ追加し、直列化の変更では読み込んだJSON値が完全に保持されるテストを行います。

廃止されたモデルはカタログに載せません。レコードに `deprecated: true` と記録されたモデルは、`scripts/refresh_catalogs.py` が更新のたびに取り除きます（`drop_deprecated_models`）。未掲載モデルの保持処理でも戻しません。更新時の消失チェックでは、以前のレコードが deprecated だったモデルの消失だけを許可し、それ以外の消失は従来どおり拒否します。個別の更新スクリプトを直接実行した場合は、その回の出力に deprecated レコードが含まれ得ますが、次回の一括更新で取り除かれます。

取り除いたモデルは `scripts/retired_models.json` に記録され（どのカタログが廃止したか付き）、ゲートウェイ側のカタログからも同じモデルを取り除くために使われます。対象は Vercel（`extra.native_model_id` が廃止済みに一致するもの）、OpenRouter・Novita・Together・Modellix media（`メーカー/モデル` のモデル部分が廃止済みに一致するもの）、Amazon の `anthropic.*`（Anthropic 側の対応モデルが廃止済みのもの）です。メーカー側のカタログに単に載っていないだけのモデルは取り除きません。

### mdx.MaaS

`src/llmcapa/data/mdx-maas.json` は、mdx.MaaS の公式モデル一覧に掲載された即時応答APIモデルのスナップショットです。次のスクリプトで公式モデル一覧ページから更新できます。

```bash
python scripts/_update_mdx_maas.py
```

カタログは OpenAI互換の `/v1/chat/completions` と Batch APIの提供状況を記録し、Responses API対応は主張しません。公開されていないデプロイ固有のコンテキスト長・出力上限・料金は `0` / `null` のままにします（例外として、公式一覧に最大128kと記載された `openai/gpt-oss-20b` のコンテキスト長を記録）。ツール呼び出しは公式一覧で明記された Gemma のみ対応として記録します。

### Cloudflare Workers AI

`src/llmcapa/data/cloudflare-workers-ai.json` は公式 Workers AI モデル一覧と各モデル詳細ページから生成します。更新スクリプトは公式の `llms.txt` インデックスからモデルIDと詳細ページを取得し、OpenAI互換APIドキュメントからChat Completions、Embeddings、GPT-OSS Responses APIの対応を読み取ります。

```bash
python scripts/_update_cloudflare_workers_ai.py
```

モデルIDをスクリプトに列挙せず、公式ページのタスク種別・機能タグ・モデル情報表を使います。未知のタスク種別からモダリティを推測せず、公式に公開されていない上限・料金は `0` / `null` のまま保持します。

### OpenAI

```bash
python scripts/_update_all_providers.py --provider openai
# または
python scripts/_update_openai.py
```

`_update_openai.py` は `https://developers.openai.com/api/docs/models/all.md` から詳細ページを動的に発見し、各ページと公式料金ページを解析します。モデル名やエイリアスをスクリプトへハードコードしません。現在の公式インデックスに存在しない既存レコードは、レガシー互換用としてのみ保持します。

### OpenRouter

```bash
python scripts/update_catalog_from_openrouter.py
```

これは `openrouter.json` **だけ**を更新します。他プロバイダーのJSONをOpenRouterデータで置き換えません。live API から再構築する場合は `scripts/_update_openrouter.py` を使います。このスクリプトは `/api/v1/models` を正確なメタデータの一次ソースとして使い、OpenRouterの `/models` を支える公開フロントエンドAPIからも有効なモデル一覧を取得します。後者にだけ存在するモデルは不足分として追加し、両方にあるモデルは一次APIの情報を優先します。

### 全ファイル対象の補正処理

`scripts/_postprocess_catalogs.py` はモデル発見やプロバイダーカタログの一括取得を行いません。既存JSONに対する補正が本体です。具体的には、公式料金メタデータ（`scripts/metadata/anthro_prices.json`、`ds_prices.json`）による Anthropic / DeepSeek の上書き、コード系モデル名パターンによる `supports_fim` の一括修正、`meta-llama` → `meta`・`x-ai` → `xai` のプロバイダー名統合、audio / video / structured / image の正規化（`_audio_capability_postprocess` 等の `apply()` を呼び出し）を行います。更新履歴とカタログ差分は `scripts/refresh_catalogs.py` が `outputs/catalog_refresh/report.md` と `report.json` に出力します。個別更新スクリプトはリポジトリ直下の履歴ファイルを作成・変更しません。

### 画像 Capability の後処理

`scripts/_image_capability_postprocess.py` は画像生成レコード用の共有後処理です。画像出力を持ち、認識可能な画像生成ファミリーに属するカタログレコードにのみ、保守的な `ImageCapability` メタデータを付与します。画像入力だけでは画像生成とみなしません。未確認の入力形式・MIME・バイト上限・ピクセル上限は推測で補完せず未設定のままにします。

この後処理は全プロバイダーのカタログを対象にするため、個別プロバイダーの更新ディスパッチャーからは自動実行しません。明示的に全体を監査・更新する場合にのみ、以下を実行します:

```bash
python scripts/_image_capability_postprocess.py
```

監査では、生成メタデータの欠落と、曖昧または画像解析系の出力レコードを区別します。

## 新しいプロバイダーの追加

新しいモデルプロバイダー（例: `cohere`）を追加する場合:

### 1. データファイルの作成

`src/llmcapa/data/<provider_name>.json` に新しいJSONファイルを作成します。

```json
{
  "models": [
    {
      "provider": "cohere",
      "model_id": "command-r-plus",
      "display_name": "Command R+",
      "context_window": 128000,
      "max_output_tokens": 4000,
      "input_modalities": ["text"],
      "output_modalities": ["text"],
      "supports_chat_completion": true,
      "supports_function_calling": true,
      "supports_json_mode": true,
      "supports_streaming": true,
      "supports_vision": false,
      "supports_reasoning": false,
      "tokenizer_name": "cohere-command",
      "pricing": {
        "input_per_1m": 2.5,
        "output_per_1m": 10.0,
        "currency": "USD"
      },
      "knowledge_cutoff": "2024-01",
      "aliases": ["cohere/command-r-plus"]
    }
  ]
}
```

### 2. 動作確認テストの追加

`tests/test_registry.py` に新しいプロバイダーが `providers()` / `list_models()` / `get()` 経由で取得できることを確認するテストを追加します（例: `test_together_provider`、`test_new_providers_registered` を参照）。現在の `test_providers()` は規模だけを検証します:

```python
def test_providers():
    p = llmcapa.providers()
    assert isinstance(p, list)
    assert len(p) > 10
    assert "openai" in p
    assert "novita" in p
```

新しいプロバイダー（例: `cohere` は `src/llmcapa/data/cohere.json` として同梱済み）のように、最低限 `providers()` に含まれることと、代表モデルが `get()` できることを検証してください。

______________________________________________________________________

## 新しい機能フラグの追加

新しい機能フラグ（例: `supports_structured_outputs`）を追加する場合:

現在の標準 `Feature` Enum（`src/llmcapa/models.py`）には、Realtime と拡張モダリティも含まれます:

- `LLMC_FEAT_INTERACTIONS_API`（プロバイダー・モデル別。未確認は `None`）
- `LLMC_FEAT_REALTIME`
- `LLMC_FEAT_FILE_INPUT`（PDFを含むファイル系入力。PDFは独立した Enum ではなく `file_input` のサブタイプとして評価されます）
- `LLMC_FEAT_SPEECH_INPUT` / `LLMC_FEAT_SPEECH_OUTPUT`
- `LLMC_FEAT_EMBEDDING_OUTPUT`（`embedding` / `embeddings` の表記揺れを吸収）
- `LLMC_FEAT_FIM`、`LLMC_FEAT_MULTIMODAL`、`LLMC_FEAT_THINKING_LEVEL`
- `LLMC_FEAT_TEXT_INPUT` / `LLMC_FEAT_IMAGE_INPUT` / `LLMC_FEAT_AUDIO_INPUT` / `LLMC_FEAT_VIDEO_INPUT`
- `LLMC_FEAT_TEXT_OUTPUT` / `LLMC_FEAT_IMAGE_OUTPUT` / `LLMC_FEAT_AUDIO_OUTPUT` / `LLMC_FEAT_VIDEO_OUTPUT`
- `LLMC_FEAT_RERANK` / `LLMC_FEAT_RERANK_OUTPUT` / `LLMC_FEAT_DECISION_OUTPUT`

Google Gemini Interactions API の対応状況は、ネイティブ Google API のフラグと分けて
`Capability.supports_interactions_api` に記録します。この値は三値（`True` / `False` / `None`）で、
Google AI と Vertex AI はそれぞれの公式対応モデル一覧に基づいて更新します。

### 1. データクラスの更新

`src/llmcapa/models.py` を開き、`Capability` データクラスにデフォルト値を持つ新しいフィールドを追加します:

```python
@dataclass(frozen=True)
class Capability:
    ...
    supports_structured_outputs: bool = False
    ...
```

### 2. 代替モデルチェッカーの更新（任意）

追加する機能が、あるモデルが別のモデルを代替できるか検証する際に必須となる重要な機能である場合、`src/llmcapa/models.py` 内の `can_be_replaced_by()` の `features_to_check` リリストに追加します:

```python
    def can_be_replaced_by(self, other: "Capability", required_features: Optional[List[str]] = None) -> bool:
        ...
        if required_features is None:
            features_to_check = [
                "vision", "function_calling", "json_mode", "json_schema",
                "streaming", "reasoning", "chat_completion", "responses_api",
                "reasoning_effort", "thinking_budget", "fim", "realtime",
                "image_output", "audio_output", "video_output",
                "decision_output",  # ここに追加
            ]
            required_features = [f for f in features_to_check if self.supports(f)]
        ...
```

### 3. JSONデータファイルの更新

`src/llmcapa/data/` 配下の関連するモデルのJSONファイルに、新しいフィールドを追加します。

### 4. ユニットテストの追加

`tests/test_advanced.py` または `tests/test_registry.py` にテストケースを追加し、新しい機能フラグが正しくパース、評価、およびキャッシュされることを検証します。

______________________________________________________________________

## CLI 出力の設計

`llmcapa list` / `search` / `find` は `src/llmcapa/cli.py` の `_resolve_columns()` /
`_sort_caps()` / `_emit()` を共有します。行生成のロジックをコマンドごとに複製しないでください。

### 表示ルール

| 項目 | 挙動 |
|---|---|
| deprecated | 同梱カタログには廃止モデルを載せないため通常は現れない。外部カタログ等で存在する場合は既定では非表示。`--all`（`--include-deprecated`）で表示し、表示時も常に有効モデルの後ろに並ぶ |
| `show` 出力 | ネストしたレコードを行展開し、`decision.question_kinds  choice, score, noul` のようにドット区切りで表示 |
| `ctx` / `out` | `-`（未確認）/ `65536` / `65.5K` / `1M`。`0` は未確認として `-` を表示する |
| `VTRJS` | vision / tools（= function_calling） / reasoning / json_mode / streaming。`-`=非対応、`?`=カタログ上未確認 |
| `mod` | テキスト以外のモダリティを `入力→出力` の形で短く表示。`i`=image、`a`=audio、`v`=video、`f`=file、`e`=embedding、`d`=decision、`s`=speech、`r`=rerank。表に無い値は単語のまま出す。テキストのみは空欄、モダリティの記録が無ければ `?` |
| `*` | deprecated マーカー（テーブル表示のみ。CSV/Markdown では `deprecated` の yes/no 列に置換） |
| `$/1M in/out` | `input_per_1m`/`output_per_1m`。USD 以外は通貨コードを前置 |
| 幅 | 端末幅（非TTYは 120）に収まるよう `model_id` を優先的に `...` で切り詰め。`--wide` で無効化 |

### 機能カラム（specialized capability）

`Capability` のネストしたレコード（`image` / `audio` / `video` / `document` / `embedding` / `rerank` / `spatial` / `decision`）は `--columns` で参照できます。

| カラム | 内容 |
|---|---|
| `decision` | decision モデルかどうか（`yes` / `no` / `?` / `-`） |
| `image` `audio` `video` `document` `embedding` `rerank` `spatial` | 対応するレコードの有無 |
| `responses_api` `interactions_api` `google_api` `anthropic_api` | 各 API の対応状況（`yes` / `no` / `?`） |
| `q_kinds` | `decision.question_kinds`（例 `choice,score,noul`） |
| `answers` | `decision.answer_fields` |
| `pck` | `returns_probabilities` / `returns_confidence` / `calibrated_confidence` の3スロット |
| `state` | `max_state_tokens`/`max_total_tokens`（例 `32K/64K`） |

判定ルール（`_cap_flag()`）:

1. ネストしたレコードが存在し、同名の主フィールドを持つ場合はその値（`decision.decision` など）。
1. レコードが存在し主フィールドを持たない場合は `yes`（`image` / `audio` / `video` は操作単位のレコードのため）。
1. レコードが無く、`output_modalities` に含まれる場合は `yes`。
1. レコードが無く、入力モダリティのみの場合は `?`。画像を入力できることは画像生成の可否を意味しないため、`yes` にはしない。
1. それ以外は `-`。

`--wide` は `name,in_mod,out_mod,cutoff` に加えて `decision,image,audio,video,responses_api,interactions_api,google_api,anthropic_api` を追加します。
`--sort` は specialized capability 名も指定できます（`yes`=1 > `-`=0 > `no` / `?`=-1。`_sort_value()` の定義どおり）。
API カラムは `--columns` で個別指定することもできます（例: `llmcapa list --provider google --columns provider,model_id,interactions_api,google_api`）。

`llmcapa find` のフィルタは `Capability.supports()` を使うため、`find image=true` は
入力モダリティとして画像を受け取るモデルも返します。カラムの `?` と一致しない場合がある点に注意してください。

### `llmcapa find`

```bash
llmcapa find decision=true
llmcapa find decision --min-context 64000 --provider typesafe
llmcapa find vision=false embedding=true --limit 20
llmcapa find --provider amazon --min-max-output 32768
```

- 位置引数は `NAME` または `NAME=BOOL`（`true/yes/y/t/1/on`・`false/no/n/f/0/off`。大文字小文字不問）。`NAME` 単独は `true`。
- `--provider` / `--min-context` / `--min-max-output` は `Registry.find()` にそのまま渡します。
- `list` / `search` と同じ描画オプション（`--format` / `--columns` / `--sort` / `--limit` / `--all` / `--wide` / `--allow-empty`）を使えます。
- 不正な真偽値は終了コード 2。

### オプション（`list` / `search` / `find` 共通）

- `--format {table,json,csv,md}` / `--json`（`--format json` の別名）
- `--columns a,b,c`（別名: `ctx`/`context_window`, `price`/`pricing`, `tools`/`function_calling` など。`_COLUMN_ALIASES` を参照）
- `--sort KEY[,KEY]`（降順は `:desc` 接尾辞、または `--sort=-ctx` 形式。`-ctx` を単独で渡すと argparse がオプションとして解釈する）
- `--limit N`（ソート後に適用。`registry.search()` 側も非 deprecated 優先でソートするため、`limit` が deprecated だけを返すことはない）
- `--all` / `--include-deprecated`
- `--wide` / `--width N`
- `--allow-empty`（0件でも終了コード0。既定は 1）

### 終了コード

| コード | 条件 |
|---|---|
| 0 | 正常（`--allow-empty` で 0 件も含む） |
| 1 | 0 件（table は stderr にメッセージ、json は `[]` を出力）、モデル未検出、取得失敗 |
| 2 | `--sort` / `--columns` の不正な値 |

JSON 出力は従来どおり `Capability.to_dict()` の全フィールドを返すため、CSV/Markdown と列構成は一致しません。

______________________________________________________________________

## 開発ワークフロー

### テストの実行

テストには `pytest` を使用します。プロジェクトのルートディレクトリから以下のコマンドを実行します:

```bash
# PYTHONPATHにsrcディレクトリを追加
set "PYTHONPATH=src;%PYTHONPATH%"
python -m pytest -v
```

### コードの検証

ビルドやコミットを行う前に、すべてのPythonファイルが正常にコンパイルできるか確認します:

```bash
python -m py_compile src/llmcapa/*.py tests/*.py
```

### パッケージのビルド

ソース配布物（sdist）とwheelバイナリをビルドする場合:

```bash
# ビルド依存関係がインストールされていない場合はインストール
pip install build hatchling

# パッケージをビルド
python -m build
```

ビルドされたファイルは `dist/` ディレクトリ配下に生成されます。

______________________________________________________________________

## Azure Catalog スクレイピング

Azure AI Foundry カタログには SSR と continuation token に関する制約があります。更新処理を変更する前に、[Azure カタログのスクレイピングノート](docs/azure_catalog_scraping.md) と `scripts/_scrape_azure_catalog.py` を確認してください。

## OpenRouter マッピング詳細

`fetch_openrouter()` が呼び出されると、OpenRouter APIのモデルスキーマは以下のように `Capability` データクラスにマッピングされます:

| 機能フィールド | OpenRouter API フィールド | マッピングロジック / フォールバック |
|---|---|---|
| `model_id` | `id` | 完全一致 |
| `display_name` | `name` | 存在しない場合は `id` にフォールバック |
| `context_window` | `context_length` | `int` にキャスト、デフォルトは `0` |
| `max_output_tokens` | `top_provider.max_completion_tokens` | `int` にキャスト、デフォルトは `0` |
| `input_modalities` | `architecture.input_modalities` | デフォルトは `["text"]` |
| `output_modalities` | `architecture.output_modalities` | デフォルトは `["text"]` |
| `provider` | — | 常に `"openrouter"`（ルートの上流名前空間は `model_id` のプレフィックスに残る） |
| `supports_function_calling` | `supported_parameters` | `"tools"` または `"function_calling"` が存在すれば `True` |
| `supports_json_mode` | `supported_parameters` | `"json_mode"`・`"response_format"`・`"structured_outputs"` のいずれかが存在すれば `True` |
| `supports_json_schema` | `supported_parameters` | `"structured_outputs"` が存在すれば `True`、それ以外は `None`（未確認） |
| `supports_reasoning` | `reasoning`（トップレベル） | 真値であれば `True` |
| `supports_reasoning_effort` | `supported_parameters` | `"reasoning"` または `"reasoning_effort"` が存在すれば `True` |
| `supports_thinking_budget` | `supported_parameters` | `"thinking"` または `"thinking_budget"` が存在すれば `True` |
| `supports_vision` | `architecture.input_modalities` | `"image"` を含めば `True` |
| `supports_streaming` / `supports_chat_completion` | — | 常に `True` |
| `supports_responses_api` | — | 常に `True`。OpenRouter のゲートウェイ転送能力であり、モデルネイティブの Responses API を意味しない |
| `pricing` | `pricing` | `prompt` と `completion` のレートを100万トークンあたりのレートに変換 |
| `aliases` | `id` | 小文字に変換された `id` がエイリアスとして追加されます |

______________________________________________________________________

## HuggingFace マッピング詳細

`fetch_huggingface()` が呼び出されると、HuggingFace API のモデルスキーマは以下のように `Capability` データクラスにマッピングされます:

| 機能フィールド | HuggingFace API フィールド | マッピングロジック / フォールバック |
|---|---|---|
| `provider` | `modelId` の `/` より前 | `org/model` の org 部分。`/` がなければ `"huggingface"` |
| `model_id` | `modelId` | `_id` にフォールバック |
| `display_name` | `modelId` | モデル ID と同一 |
| `context_window` | `cardData.model_data.context_window` / `cardData.context_window`・`context_length` / `config.max_position_embeddings`・`n_positions`・`n_ctx` | デフォルト `4096` |
| `max_output_tokens` | `cardData.model_data.max_output_tokens` / `cardData.max_output_tokens` | デフォルト `2048` |
| `input_modalities` | `pipeline_tag` | `image-text-to-text` / `visual-question-answering` / `image-feature-extraction` の場合 `["text", "image"]`、それ以外は `["text"]`。`output_modalities` は常に `["text"]` |
| `supports_vision` | `pipeline_tag` | 上記3種のいずれかなら `True` |
| `supports_chat_completion` | `pipeline_tag` | `text-generation`・`image-text-to-text`・`conversational` なら `True` |
| `supports_streaming` | — | 常に `True`（`supports_function_calling` / `supports_json_mode` は `False`） |

## データ更新ポリシー

プロバイダー別のモデルデータを更新する際は、データの出所を混同しないこと。

- `openrouter.json` には OpenRouter から取得したモデルデータだけを格納する。
- OpenRouter のデータを、他プロバイダーのデータファイル（`google.json`、`anthropic.json` など）へ流用・上書きしてはならない。
- 他プロバイダーのデータは、原則として各プロバイダーの公式 API、公式ドキュメント、または当該プロバイダー専用の更新スクリプトから取得する。
- 複数プロバイダーを更新する場合も、プロバイダーごとに取得・内容確認・差分確認を行う。一括処理で OpenRouter データを他プロバイダーへ配布してはならない。
- 更新前に既存の未コミット変更を確認し、必要に応じてバックアップを作成する。

## Modellix 集約カタログ

Modellix は LLM ゲートウェイと画像・動画・音声のメディア API を提供する集約サービスです。Bundled catalog では、次の2ファイルを別々の出所として管理します。

- `src/llmcapa/data/modellix.json`: 公式 LLM カタログのスナップショット（29件）
- `src/llmcapa/data/modellix_media.json`: 公式ドキュメントインデックス由来のメディアモデル（178件）

両ファイルの `provider` は `modellix` とし、上流プロバイダーはモデルIDのプレフィックス（例: `kling/kling-v3-t2v`）に保持します。Modellix は集約カタログなので、ネイティブプロバイダーのデータを上書きしないよう、`Registry._load_bundled()` では集約ファイル群（`openrouter.json`、`novita.json`、`azure_foundry.json`、`lmstudio.json`、`vllm.json`、`ollama.json`、`modellix.json`、`modellix_media.json`）として最後にロードします。ローカル実行環境のモデルIDが重複する場合も、flat な `_models` 側では native catalog を優先します。

同じくローカル推論バックエンドの `vllm.json` と `lmstudio.json` はHugging Faceモデル一覧から生成し、Responses APIや構造化出力など各サーバー固有のAPI機能を生成タスクごとに上書きします。ツール呼び出しなどモデルのテンプレートに依存する機能は、バックエンドがAPIを提供するだけでは対応扱いにしません。カタログへの掲載は、モデルが任意のサーバーバージョンやハードウェアで実行できることを保証しません。

更新時の参照先は `https://docs.modellix.ai/llms.txt`、`https://www.modellix.ai/llm`、および Modellix の公式モデルドキュメントです。OpenRouter のデータを Modellix カタログへ流用してはなりません。メディアモデルはトークン系の `context_window` / `pricing` が提供されない場合があるため、未確認値は推測で補完せず `0` または `null` とし、モダリティと公式ドキュメントURLを `extra` に記録します。

## SQLite配布用インデックス

JSONを正本として保持します。配布用DBは開発者のPCで生成し、JSONと一緒にコミットします。
GitHub ActionsやwheelビルドではDBを生成・更新しません。

リポジトリのルートで、JSONを更新した後に実行してください。

```bat
python scripts/build_catalog_db.py
python scripts/build_catalog_db.py --check
python scripts/verify_catalog_parity.py
git add src/llmcapa/data/catalog.sqlite3
```

JSON変更も同じコミットに含めてください。DBは `src/llmcapa/data/catalog.sqlite3` に生成され、
通常のwheelのパッケージデータとして同梱されます。
DBには元JSON/メタデータのSHA-256を保存します。CIでは未コミット・欠落・更新漏れを検出し、
DBを再生成せず整合性を検証します。WindowsとLinuxの改行差はハッシュ計算時に正規化します。
GitHub Actionsの自動JSON更新PRも、マージ前にPCでDBを再生成して同じブランチへコミットしてください。
GitHubの単一ファイル上限を考慮し、モデル詳細は256レコード単位でzlib圧縮し、
検索インデックスにはWITHOUT ROWIDを用いて重複格納を抑えます。
DBが100 MiBを超える場合は既存DBを置き換えずエラーにします。
ユーザー環境のGitHubダウンロードキャッシュ、旧形式の永続上書きファイル、OpenRouterキャッシュは生成対象外です。旧形式の永続上書きは現在のRegistryでは読み込みません。
既存レジストリのプロバイダー別・flat・エイリアスの優先順位を保存します。
実行時はSQLiteを優先し、利用できない場合はJSONへフォールバックします。
`verify_catalog_parity.py` はユーザーキャッシュを読み込まず、同梱JSONとSQLiteの全モデル・
全Capability属性・登録順序・全エイリアス・全検索候補を比較します。検索APIの代表ケースも
照合し、不一致やSQLiteからのフォールバックがあれば異常終了します。CIのqualityジョブで
一度だけ実行し、DBやJSONは変更しません。永続ユーザーカタログのoverride機能は廃止しており、回帰テストで起動時に無視されることを確認します。

### ユーザーキャッシュの自動整理

通常のRegistry初期化時に、`~/.llmcapa` の再取得可能な一時JSONキャッシュだけを整理します。
対象はOpenRouter、Hugging Faceの全件・件数指定キャッシュ、GitHub取得キャッシュです。
新規キャッシュには取得時のTTLを保存し、OpenRouter/GitHubは起動時の利用も考慮して最低24時間保持します。
期限情報がない旧形式のファイルは更新から30日経過後に削除します。
旧形式の永続カタログ（`catalogs/github`）、バックアップ、未知のファイルは自動削除しません。旧形式の永続カタログは読み込み対象ではなく、必要なら利用者が個別に削除できます。旧SQLite世代ファイルも自動削除しません。期限切れキャッシュを削除できない場合は起動を継続します。
