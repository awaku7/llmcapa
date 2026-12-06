# SQLite カタログの列分離 設計メモ

状態: 実装済み（2026-12-06）。対象は `catalog.sqlite3` の形式と、その読み側
（`src/llmcapa/_catalog_db.py` と `src/llmcapa/_catalog_index.py`）。

## 1. 目的

カタログのレコードは `Capability` という決まった形を持つのに、DB では
中身を丸ごと JSON にして圧縮ブロックへ入れている。そのため、条件検索でも
全件読みでも「全レコードを実体化してから確かめる」しかできず、遅い。

普遍的な情報（全レコード共通の形の項目）は列にし、形が決まらない部分
だけを JSON に残す。

## 2. 不変条件

- SDK の出力は変えない（全件スナップショットで前後比較する）。
- カタログ JSON ファイルは変えない。DB は今までどおり JSON から
  作り直せる派生物。
- ライブラリの実行時依存は増やさない（標準ライブラリのみ）。
- 旧形式の DB（user_version 1〜4）は今までどおり読める。
- 新形式の DB を旧版の読み側が開いた場合は、版チェックで弾かれて
  JSON 読みに倒れる（壊れない）。

## 3. 現状と計測（2026-12-06、main 0ff0142 で計測）

- 形式は user_version 4。本体は `capability_blocks` に最大 256 件ずつの
  JSON リストを zlib 圧縮して格納（909 ブロック、実体化対象 232,476 件）。
- `list_models()` 初回 約 26 秒。内訳は JSON のパース 約 17.6 秒 +
  解凍 約 2.3 秒で、SQL 自体は 約 0.6 秒。
- 読み側は直近の 1 ブロックしか保持しないため、全件走査では同じ
  ブロックを平均 5 回以上パースし直していた（909 ブロックに対し
  4,876 回）。ブロック単位にまとめて読む試作では 26 秒 → 6.5 秒。
- `find()` は条件を見る前に全プロバイダのレコードを実体化する。
  `find(supports_vision=True)` で 約 26 秒。
- 先行例: リージョン情報は版 4 で `record_regions` 表に分離済み。

## 4. 列にする項目

`capabilities` テーブルに列を足す。NULL は「不明」を表す
（`supports_*` は True / False / 不明 の 3 値で、不明と False は
意味が違うため、列も NULL 可とする）。

| 項目 | 型 | 備考 |
|---|---|---|
| display_name | INTEGER | `strings` で共有化（7万種を23万件で使い回す） |
| context_window | INTEGER | 全件にある |
| max_output_tokens | INTEGER | 全件にある |
| deprecated | INTEGER (0/1) | |
| supports_function_calling | INTEGER (0/1, NULL 可) | 以下 18 個の `supports_*` |
| supports_json_mode | 同上 | |
| supports_streaming | 同上 | |
| supports_vision | 同上 | |
| supports_reasoning | 同上 | |
| supports_chat_completion | 同上 | |
| supports_responses_api | 同上 | |
| supports_reasoning_effort | 同上 | |
| supports_thinking_budget | 同上 | |
| supports_anthropic_api | 同上 | |
| supports_google_api | 同上 | |
| supports_fim | 同上 | |
| supports_realtime | 同上 | |
| supports_json_schema | 同上 | |
| supports_thinking_level | 同上 | |
| supports_tool_search | 同上 | |
| supports_reasoning_mode | 同上 | |
| supports_interactions_api | 同上 | |
| price_input_per_1m | REAL (NULL 可) | 通貨とセットで列にする（下記） |
| price_output_per_1m | REAL (NULL 可) | 同上 |
| price_currency | INTEGER | 通貨コードを `strings` で共有化 |
| license_type | INTEGER | 既存の `strings` テーブルで共有化 |
| tokenizer_name | INTEGER | 同上 |
| knowledge_cutoff | TEXT | |
| input_modalities | INTEGER | モダリティマスターへの参照（下記） |
| output_modalities | INTEGER | 同上 |

モダリティはマスター化する。値の種類自体は少なく（入力 10 種、
出力 17 種）、リストの組み合わせも入力 57 種、出力 42 種しかない
（2026-12-06 計測）。同じリストが全レコードに繰り返し現れるため、
DB 内に `modality_lists` テーブル（id とリスト本体の対応表）を置き、
列にはその id だけを持つ。

モダリティの値の種類は「データ」であって「形式」ではない。種類ごとに
列を分けることはしない。将来新しいモダリティや新しい組み合わせが
増えたら、マスターの末尾に足すだけ（既存の id は変えない。マスター化
の追加のみの規則と同じ）で、DB の版上げは要らない。

なお、カタログ JSON 側ではモダリティをマスター化しない（第 5 段階の
判断のまま。更新スクリプト 49 本が読み書きするため）。マスター化は
派生物である DB の中だけの話で、閉じている。

`provider` と `model_id` は既存の表（providers / strings）で
すでに列として引けるため、追加しない。

価格は、通貨を問わず中心の2値（input_per_1m / output_per_1m）と
通貨コードを列にする。実測では価格のある 4,494 件すべてに通貨の
明記があり、内訳は USD 4,482 件、JPY 11 件、CNY 1 件。値は元の
通貨のまま持つ（換算はしない。SDK の出力が変わるため）。0.0（無料）
も実在の値なので、NULL（価格なし）と区別する。キャッシュ価格や
従量の注記など残りの価格情報は、復元が正確になるよう JSON の
残りにそのまま残す。将来、通貨の明記がない価格が現れた場合は、
その価格は丸ごと残りに置く（列には入れない）。

## 5. JSON に残す項目

ブロック内のレコード JSON から、上記の列項目を取り除いた残りを持つ。

- `extra`（形が決まらない部分。本来の JSON の居場所）
- `pricing` の残り（中心2値と通貨を除いた部分。決め事 2 で確定）
- `aliases`（別名表が別にあるが、復元の正はこちら）
- `reasoning_effort_values`、`thinking_budget_values`、
  `thinking_level_values`、`thinking_control`（少数派の値リスト）
- サブオブジェクト群: `image`、`audio`、`video`、`document`、
  `embedding`、`rerank`、`spatial`、`decision`、`computer_use`、
  `responses_api`、`tool_search`
- `regions` は既存の `record_regions` 表のまま

計測: 保存レコード 73,365 件で、JSON は 53.2 MB → 残り 20.5 MB
（39%）になる。ブロックのパースは相応に軽くなる。

## 6. 読み側の変更

### 6.1 実体化

`_capability()` は、列の値とブロック内の残り JSON を合わせて
1 レコードを復元する。あわせて、1 回の読み出しの中では同じ
ブロックのレコードをまとめて処理する（3 節の試作の取り込み）。

### 6.2 find() の SQL 絞り込み

`find()` の条件のうち、列だけで判定できるものだけを SQL で
先に絞る。判定できる条件:

- `min_context_window`、`min_max_output_tokens`（列の大小比較）
- `include_deprecated=False`（deprecated 列）
- `supports_*` フラグのうち、第 4 節の 18 個に対応するもの
  （True は列 = 1、False は列 = 0。不明（NULL）はどちらにも
  入らない。今の `supports()` の 3 値の意味と一致する）

条件に列で判定できないもの（モダリティ由来の特徴、extra 由来の
特徴など）が 1 つでも混ざる場合は、絞り込みを使わず今までどおり
全件を実体化する。絞った場合も、実体化した候補には今までどおり
Python 側の条件判定をそのまま適用する（結果が変わらないことの
担保）。メモリ上の追加・上書きがある場合も対象外とし、今の経路を
使う。

## 7. DB 形式の版上げ

- user_version を 5 に上げる。作り側（`_catalog_db.build_catalog`）は
  版 5 のみを書く。版 5 では `capabilities` への列追加と、
  `modality_lists` テーブルの追加を行う。
- 読み側は版 1〜5 を受け付ける。版 5 未満は今の経路、版 5 は
  列を使う経路。
- 論理スキーマ（models / flat_models / aliases のビュー）は
  今までどおり維持する。

## 8. 期待値

- `find(supports_vision=True)`: 約 26 秒 → 約 5 秒（実測。該当
  39,805 件の実体化だけになる）。
- 条件が絞れる検索（大きなコンテキスト長 + 珍しいフラグ等）は
  1 秒未満（実測 0.4 秒）。
- `list_models()`: 残り JSON が小さくなる分と、ブロック単位の
  読みの取り込みで、約 26 秒 → 約 7 秒（実測）。
- DB サイズ: 42.9 MB → 53.0 MB（実測）。ブロックは大きく縮んだが、
  23 万行に列を持たせる行側の増分が上回った。100 MB の上限には
  十分な余裕がある。

## 9. 実施手順

1. 作り側: 版 5 のスキーマと列への書き出し。`build_catalog_db.py
   --check` が通ること。
2. 読み側: 列と残りの合成、ブロック単位の読み。
3. `find()` の SQL 絞り込み。
4. 検証: SDK 出力の全件スナップショットが変更前と一致すること。
   全テスト通過。対象ファイルの black / ruff。
5. `catalog.sqlite3` を作り直して一緒にコミットする。

## 10. 決め事

1. **モダリティは列にし、DB 内でマスター化する**（確定）。
   値の種類はデータとして持ち、将来増えても形式は変えない
   （第 4 節）。
2. **pricing は通貨を問わず、中心2値と通貨を列にする**（確定）。
   それ以外の価格情報は残りに置く。
