# Developer Guide

This document explains how to develop, extend, and maintain the `llmcapa` library.

______________________________________________________________________

## Project Structure

```
llmcapa/
├── pyproject.toml          # Build configuration (Hatchling / PEP 621)
├── LICENSE                 # Apache License 2.0
├── README.md               # User documentation
├── DEVELOP.md              # This guide
├── src/llmcapa/
│   ├── __init__.py         # Public API entry point
│   ├── models.py           # Capability dataclass and feature evaluation
│   ├── registry.py         # In-memory registry, loading, OpenRouter/HuggingFace fetching
│   ├── cli.py              # Command-line interface
│   ├── tokenizer.py        # Token counting (offline, provider-specific)
│   └── data/               # Bundled offline capability data (JSON)
│       ├── __init__.py
│       ├── openai.json
│       ├── anthropic.json
│       └── ...
└── tests/                  # Unit tests (pytest)
    ├── test_registry.py
    ├── test_cache.py
    └── test_advanced.py
```

______________________________________________________________________

## Design Philosophy

1. **Offline-First**: Core capability data is bundled statically inside the package as JSON files. `get()` / `search()` make no network requests and resolve only against bundled catalogs plus additive OpenRouter API cache entries; misses never trigger a fetch. Fetching the published llmcapa GitHub catalog happens only when `fetch_github_catalog` is called explicitly. Explicit refreshes replace bundled JSON when writable and back up old files under `~/.llmcapa/github_catalog_backups`. With `write_bundled=False` or a read-only package, fetched records are process-local only. Durable user catalog overrides are not written or loaded; GitHub response caches are used only during explicit fetch calls and never overlay bundled data at startup.
1. **Zero Runtime Dependencies**: The library must run using only the Python standard library. External packages (like `pytest` or `build`) are strictly for development/testing.
1. **Immutability & Performance**: The `Capability` dataclass is `frozen=True`. To avoid redundant calculations during feature checks, evaluation results are cached internally using memoization.

______________________________________________________________________

______________________________________________________________________

## Provider Aliases & Normalization

`get()`, `list_models()`, and `search()` accept provider names that are normalized and alias-resolved before lookup.

### Normalization

1. Lowercase
1. Unify separators `_. \t` → `-` (e.g. `azure_openai` → `azure-openai`, `X AI` → `x-ai`)

### Built-in aliases (`Registry._provider_aliases`)

| Canonical provider | Accepted aliases |
|---|---|
| `deepseek` | `deepseek-ai` |
| `meta` | `meta-llama` |
| `mistral` | `mistralai` |
| `xai` | `x-ai`, `grok` |
| `anthropic` | `claude` |
| `openai` | `open-ai` |
| `google` | `google-ai` |
| `vertex-ai` | `vertexai` |
| `azure-openai` | `azure` |
| `zhipu` | `zai`, `z-ai` |
| `moonshotai` | `moonshot`, `kimi` |
| `amazon` | `bedrock`, `aws-bedrock`, `aws` |
| `xiaomi` | `mimo` |
| `huggingface` | `hf` |
| `qwen` | `alibaba`, `dashscope` |
| `lmstudio` | `lm-studio`, `lm_studio` |
| `mdx-maas` | `mdx`, `mdxmaas` (`mdx.MaaS` normalizes to `mdx-maas`) |
| `cloudflare-workers-ai` | `cloudflare`, `workers-ai` |

Examples:

```python
import llmcapa

# All resolve to the same provider catalog
llmcapa.list_models(provider="grok")
llmcapa.list_models(provider="x-ai")
llmcapa.list_models(provider="xai")

llmcapa.get("claude-sonnet-4", provider="claude")   # → anthropic
llmcapa.search("gpt-4o", provider="azure")          # → azure-openai
```

When adding a new alias, update `_provider_aliases` in `src/llmcapa/registry.py` and add tests under `tests/test_registry.py`.

### `search(provider=None)`

- `provider` is **optional** (since 0.4.0).
- When omitted, search iterates all providers via `list_models` / `_by_provider` (not the flat `_models` index), so the same model id under multiple providers is preserved.
- When provided, the same alias/normalization path as `list_models`/`get` is used.

Route-qualified IDs such as `meta/muse-spark-1.3` belong to the `openrouter` catalog. Native catalogs do not add that aggregator route prefix as an alias; however, a native provider's own model namespace may legitimately contain a slash (for example, Novita's `baichuan/baichuan-m2-32b`). Use `provider="openrouter"` when searching for an OpenRouter route.

## Catalog updater policy

Provider catalogs are updated by provider-specific scripts using each provider's official sources. There is no supported script that bulk-replaces all provider catalogs with OpenRouter data.

Native provider catalogs must never fetch OpenRouter for record data. `openrouter.json` is the only file built from the OpenRouter API (`scripts/_update_openrouter.py`); all other `scripts/_update_*.py` scripts parse official documentation pages or official model APIs directly. The `scripts/openrouter_providers/` shims exist only for historical reference and must not be imported by active updaters.

### Regional availability metadata

Regional availability is recorded directly as a `regions` object on provider catalog records (currently `amazon.json`, `vertex-ai.json`, and `azure_foundry.json`). Entries record cloud region/location names only; do not add service availability by country (for example the Gemini API / AI Studio country list). Model-specific Vertex AI and Bedrock records keep direct locations separate from multi-region endpoints and cross-Region inference-profile source Regions. Keep the official `source_url` and `checked_at` on each record. Provider updater scripts rebuild on top of existing records, so recorded `regions` carry over refreshes.

Bedrock and Vertex AI region data is refreshed from the official documentation pages by `scripts/_region_capability_postprocess.py` (parsers: `scripts/_scrape_amazon_regions.py`, `scripts/_scrape_vertex_regions.py`):

Azure Foundry region data is refreshed by the same postprocess (parser: `scripts/_scrape_azure_regions.py`; source: the Microsoft Learn "Region availability for Foundry Models sold by Azure" page). The Azure catalog carries one record per model name, so the recorded regions are the union over every listed version and deployment type (Global Standard, Data Zone Standard, Standard/Regional, the provisioned variants, and the batch variants): the regions where the model can be deployed at all. Which deployment types a region supports is documented on the source page.

```bash
python scripts/_region_capability_postprocess.py
```

After changing region data, rebuild and validate the bundled SQLite snapshot:

```bash
python scripts/build_catalog_db.py
python scripts/build_catalog_db.py --check
```

### mdx.MaaS

`src/llmcapa/data/mdx-maas.json` contains the models currently listed for the mdx.MaaS immediate-response API. Refresh it from the provider's official public model sheet with:

```bash
python scripts/_update_mdx_maas.py
```

The catalog records the OpenAI-compatible `/v1/chat/completions` endpoint and Batch API availability. It does not claim Responses API support. Unpublished deployment context/output limits and pricing remain `0`/`null`; the model sheet's 128k context statement is retained for `openai/gpt-oss-20b`. Tool calling is marked supported only for the Gemma entry, where the official sheet explicitly documents it.

### Cloudflare Workers AI

`src/llmcapa/data/cloudflare-workers-ai.json` is generated from the official Workers AI model index and each linked model page. The updater also reads Cloudflare's OpenAI compatibility documentation for the account-scoped base URL and GPT-OSS Responses API support.

```bash
python scripts/_update_cloudflare_workers_ai.py
```

Model IDs, task types, feature badges, context windows, and token prices are parsed from official pages; the script does not maintain a model-ID roster or infer features from free-form descriptions. Only documented task labels are mapped to modalities; unknown task labels keep empty modalities. Unpublished limits/prices remain `0`/`null`.

### OpenAI

```bash
python scripts/_update_all_providers.py --provider openai
# or
python scripts/_update_openai.py
```

`_update_openai.py` discovers model detail pages from `https://developers.openai.com/api/docs/models.md` and parses those pages plus the official pricing page. Model names and aliases are not hard-coded. Existing records missing from the current official index are retained only as legacy compatibility records.

### OpenRouter

```bash
python scripts/update_catalog_from_openrouter.py
```

This updates **only** `openrouter.json`; it does not replace other provider JSON files. For a live rebuild, use `scripts/_update_openrouter.py`. It treats `/api/v1/models` as authoritative for detailed metadata and also discovers active model cards through the public frontend API backing OpenRouter's `/models` page. Models found only in the frontend catalog are added as fallbacks; API records take precedence when both sources contain the same model ID.

### Cross-file post-processing

`scripts/_postprocess_catalogs.py` performs corrections and validation on existing JSON files. It does not discover models or fetch all providers.

### Audio Capability post-processing

`scripts/_audio_capability_postprocess.py` is the shared post-processing step for audio records. It derives conservative `AudioCapability` metadata from the recorded modalities. The `speech` output modality is reserved for speech synthesis and realtime voice; general audio output (music, sound effects, spoken content mixed into other media) is recorded as `audio`. A music model is not a speech model even though it shares the `audio` output modality, so the generic derivation does not set `speech_generation` for music models. Tests require every record with a `speech` output modality to carry an `audio` capability block, so a newly added speech model cannot silently miss this step.

### Image Capability post-processing

`scripts/_image_capability_postprocess.py` is the shared post-processing step for image-generation records. It adds only conservative `ImageCapability` metadata when a catalog record has image output and a recognizable image-generation family. Image input alone is not treated as image generation. Unknown input formats, MIME types, byte limits, and pixel limits remain unset rather than being guessed.

`_update_all_providers.py` runs this step after a provider updater succeeds. Run the image audit directly with:

```bash
python scripts/_image_capability_postprocess.py
```

The audit distinguishes missing generation metadata from ambiguous or image-analysis output records.

`scripts/_scrape_image_capabilities.py` contains provider-specific official-page parsers for Amazon, Google, ByteDance, xAI, Qwen, MiniMax, Meta, and Microsoft. Each corresponding provider updater invokes its parser after writing the catalog, and `_update_all_providers.py` provides the same hook for dispatched updates. `_postprocess_catalogs.py` can run all image parsers as a batch. Network or layout failures are non-fatal and preserve existing catalog values.

## Adding a New Provider

To add a new model provider (e.g., `cohere`):

### 1. Create a Data File

Create a new JSON file under `src/llmcapa/data/<provider_name>.json`.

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
      "aliases": ["command-r-plus-latest"]
    }
  ]
}
```

### 2. Update the Provider Test List

Open `tests/test_registry.py` and add your new provider name to the `expected` set in `test_providers()`:

```python
def test_providers():
    provs = llmcapa.providers()
    expected = {
        "openai", "anthropic", "google",
        "xai", "meta", "mistral", "qwen", "deepseek", "nvidia",
        "microsoft", "amazon", "ntt", "customer-cloud", "elyza",
        "softbank", "nec", "fujitsu", "pfn",
        "cohere",  # Add here
    }
    assert expected <= set(provs)
```

______________________________________________________________________

## Adding a New Feature Flag

To add a new capability/feature flag (e.g., `supports_structured_outputs`):

The standard `Feature` enum also includes Realtime and extended modalities:

- `LLMC_FEAT_INTERACTIONS_API` (provider- and model-specific; `None` means unverified)
- `LLMC_FEAT_REALTIME`
- `LLMC_FEAT_FILE_INPUT` (file inputs, including PDF as a subtype)
- `LLMC_FEAT_SPEECH_INPUT` / `LLMC_FEAT_SPEECH_OUTPUT`
- `LLMC_FEAT_EMBEDDING_OUTPUT` (normalizes `embedding` and `embeddings`)

PDF is intentionally evaluated as `file_input` rather than having a separate enum member.

Google Gemini Interactions API support is stored separately from the native Google API flag:
`Capability.supports_interactions_api` is tri-state, and the Google and Vertex AI catalogs use
their respective official supported-model lists.

### 1. Update the Dataclass

Open `src/llmcapa/models.py` and add the new field to the `Capability` dataclass with a default value:

```python
@dataclass(frozen=True)
class Capability:
    ...
    supports_structured_outputs: bool = False
    ...
```

### 2. Update the Replacement Checker (Optional)

If the new feature is a critical capability that should be verified when checking if one model can replace another, add it to the `features_to_check` list in `can_be_replaced_by()` inside `src/llmcapa/models.py`:

```python
    def can_be_replaced_by(self, other: "Capability", required_features: Optional[List[str]] = None) -> bool:
        ...
        if required_features is None:
            features_to_check = [
                "vision", "function_calling", "json_mode", "streaming",
                "reasoning", "chat_completion", "responses_api",
                "reasoning_effort", "thinking_budget", "image_output",
                "audio_output", "video_output",
                "structured_outputs"  # Add here
            ]
            required_features = [f for f in features_to_check if self.supports(f)]
        ...
```

### 3. Update JSON Data Files

Add the new field to the relevant models in the JSON files under `src/llmcapa/data/`.

### 4. Add Unit Tests

Add test cases in `tests/test_advanced.py` or `tests/test_registry.py` to verify that the new feature flag is correctly parsed, evaluated, and cached.

______________________________________________________________________

## CLI Output Design

`llmcapa list` and `llmcapa search` share `_resolve_columns()` / `_sort_caps()` /
`_emit()` in `src/llmcapa/cli.py`. Do not duplicate row-building logic per command.

### Rendering rules

| Item | Behavior |
|---|---|
| deprecated | Hidden by default. `--all` (`--include-deprecated`) shows them, and they always sort after active models |
| `show` output | Nested records are expanded as dotted rows, e.g. `decision.question_kinds  choice, score, noul` |
| `ctx` / `out` | `-` (unverified) / `65536` / `65.5K` / `1M`. A stored `0` renders as `-` so unknown is not mistaken for zero |
| `VTRJS` | vision / tools (function calling) / reasoning / json_mode / streaming. `-` = unsupported, `?` = unknown in the catalog |
| `mod` | Non-text modalities compactly as `in→out`: `i` = image, `a` = audio, `v` = video, `f` = file, `e` = embedding, `d` = decision, `s` = speech, `r` = rerank; values outside the table render as the word itself. Text-only renders blank; no modalities recorded renders `?` |
| `*` | Deprecated marker for table output only; csv/markdown replace it with an explicit `deprecated` yes/no column |
| `$/1M in/out` | `input_per_1m`/`output_per_1m`; non-USD currencies are prefixed with the currency code |
| Width | Fits the terminal width (120 when piped) by shortening `model_id` with `...`; `--wide` disables it |

### Capability columns (specialized records)

The nested `Capability` records (`image` / `audio` / `video` / `document` / `embedding` /
`rerank` / `spatial` / `decision`) are reachable through `--columns`.

| Column | Content |
|---|---|
| `decision` | Whether the model is a decision model (`yes` / `no` / `?` / `-`) |
| `image` `audio` `video` `document` `embedding` `rerank` `spatial` | Presence of the corresponding record |
| `responses_api` `interactions_api` `google_api` `anthropic_api` | Support for the corresponding API surface (`yes` / `no` / `?`) |
| `q_kinds` | `decision.question_kinds` (e.g. `choice,score,noul`) |
| `answers` | `decision.answer_fields` |
| `pck` | Three slots: `returns_probabilities`, `returns_confidence`, `calibrated_confidence` |
| `state` | `max_state_tokens`/`max_total_tokens` (e.g. `32K/64K`) |

Resolution rules (`_cap_flag()`):

1. A nested record with a same-named primary field reports that value (`decision.decision`).
1. A record without a primary field reports `yes` (`image` / `audio` / `video` are per-operation records).
1. No record but the name is in `output_modalities` reports `yes`.
1. No record and input modality only reports `?`. Accepting images as input says nothing about image generation, so it is not `yes`.
1. Otherwise `-`.

`--wide` adds `decision,image,audio,video,responses_api,interactions_api,google_api,anthropic_api` on top of `name,in_mod,out_mod,cutoff`.
`--sort` also accepts specialized capability names (`yes`=1 > `no`=0 > `?`=-1).
The API surface columns are also independently selectable with `--columns`, for example
`llmcapa list --provider google --columns provider,model_id,interactions_api,google_api`.

`llmcapa find` filters through `Capability.supports()`, so `find image=true` also returns
models that accept images as input. That can disagree with the `?` shown in the column.

### `llmcapa find`

```bash
llmcapa find decision=true
llmcapa find decision --min-context 64000 --provider typesafe
llmcapa find vision=false embedding=true --limit 20
llmcapa find --provider amazon --min-max-output 32768
```

- Positional arguments are `NAME` or `NAME=BOOL` (`true/false/yes/no/1/0/on/off`); a bare `NAME` means `true`.
- `--provider` / `--min-context` / `--min-max-output` are passed straight to `Registry.find()`.
- It reuses the `list` / `search` rendering options (`--format` / `--columns` / `--sort` / `--limit` / `--all` / `--wide` / `--allow-empty`).
- An invalid boolean exits with code 2.

### Options (shared by `list` and `search`)

- `--format {table,json,csv,md}` / `--json` (alias for `--format json`)
- `--columns a,b,c` (aliases such as `ctx`/`context_window`, `price`/`pricing`, `tools`/`function_calling`; see `_COLUMN_ALIASES`)
- `--sort KEY[,KEY]` (descending via the `:desc` suffix or the `--sort=-ctx` form; a bare `-ctx` is parsed by argparse as an option)
- `--limit N` (applied after sorting; `registry.search()` also sorts non-deprecated first, so `limit` can never return deprecated entries only)
- `--all` / `--include-deprecated`
- `--wide` / `--width N`
- `--allow-empty` (exit 0 on no match; default is 1)

### Exit codes

| Code | Condition |
|---|---|
| 0 | Success (including no match with `--allow-empty`) |
| 1 | No match (message on stderr for table, `[]` for json), model not found, fetch failure |
| 2 | Invalid `--sort` or `--columns` value |

JSON output still returns every `Capability.to_dict()` field, so its column set does not match csv/markdown.

______________________________________________________________________

## Development Workflow

### Running Tests

We use `pytest` for testing. Run the following command from the project root directory:

```bash
# Set PYTHONPATH to include the src directory
set "PYTHONPATH=src;%PYTHONPATH%"
python -m pytest -v
```

### Code Verification

Before building or committing, verify that all Python files compile successfully:

```bash
python -m py_compile src/llmcapa/*.py tests/*.py
```

### Building the Package

To build the source distribution (sdist) and wheel binary:

```bash
# Install build dependencies if not already installed
pip install build hatchling

# Build the package
python -m build
```

The built files will be generated under the `dist/` directory.

______________________________________________________________________

## Azure Catalog Scraping

The Azure AI Foundry catalog has SSR and continuation-token pagination constraints. See [the Azure catalog scraping notes](docs/azure_catalog_scraping.md) and `scripts/_scrape_azure_catalog.py` before changing the updater.

## OpenRouter Mapping Details

When `fetch_openrouter()` is called, it maps the OpenRouter API model schema to our `Capability` dataclass as follows:

| Capability Field | OpenRouter API Field | Mapping Logic / Fallback |
|---|---|---|
| `model_id` | `id` | Exact match |
| `display_name` | `name` | Falls back to `id` if missing |
| `context_window` | `context_length` | Cast to `int`, default `0` |
| `max_output_tokens` | `top_provider.max_completion_tokens` | Cast to `int`, default `0` |
| `input_modalities` | `architecture.input_modalities` | Default `["text"]` |
| `output_modalities` | `architecture.output_modalities` | Default `["text"]` |
| `supports_function_calling` | `supported_parameters` | `True` if `"tools"` or `"tool_choice"` is present |
| `supports_json_mode` | `supported_parameters` | `True` if `"structured_outputs"` or `"response_format"` is present |
| `supports_reasoning` | `supported_parameters` | `True` if `"reasoning"` or `"include_reasoning"` is present |
| `supports_reasoning_effort` | `supported_parameters` | `True` if `"reasoning"` is present |
| `pricing` | `pricing` | Converts `prompt` and `completion` rates to per-1M token rates |
| `aliases` | `id` | Lowercased `id` is added as an alias |

______________________________________________________________________

## HuggingFace Mapping Details

When `fetch_huggingface()` is called, it maps the HuggingFace API model schema to our `Capability` dataclass as follows:

| Capability Field | HuggingFace API Field | Mapping Logic / Fallback |
|---|---|---|
| `model_id` | `modelId` | Falls back to `_id` |
| `display_name` | `modelId` | Matches the model id |
| `context_window` | `cardData.model_data.context_window` / `config.max_position_embeddings` | Default `4096` |
| `max_output_tokens` | `cardData.model_data.max_output_tokens` | Default `2048` |
| `input_modalities` | `pipeline_tag` | `["text", "image"]` for `image-text-to-text`, else `["text"]` |
| `supports_vision` | `pipeline_tag` | `True` if pipeline is `image-text-to-text` or `visual-question-answering` |
| `supports_chat_completion` | `pipeline_tag` | `True` if `text-generation` or `image-text-to-text` |

## Modellix Aggregated Catalog

Modellix provides an LLM gateway and media APIs for image, video, and audio. In the bundled catalog, the two sources are kept separate:

- `src/llmcapa/data/modellix.json`: snapshot of the official LLM catalog (29 records)
- `src/llmcapa/data/modellix_media.json`: media models from the official documentation index (178 records)

Both files use `provider="modellix"`; upstream providers remain in the model ID prefix, such as `kling/kling-v3-t2v`. Because Modellix is an aggregated catalog, `Registry._load_bundled()` loads these files last so native provider data is not overwritten.

Refresh from `https://docs.modellix.ai/llms.txt`, `https://www.modellix.ai/llm`, and Modellix's official model documentation. Do not reuse OpenRouter data for the Modellix catalog. Media models may not publish token-oriented `context_window` or `pricing`; keep unverified values at `0` or `null` and record modalities and official documentation URLs in `extra` rather than inventing values.
