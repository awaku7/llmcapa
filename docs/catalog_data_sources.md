# Catalog Data Sources

This document describes how each provider's catalog data is collected, including
any SSR (Server-Side Rendering) limitations and known issues.

---

## OpenAI

| Item | Detail |
|---|---|
| **Data file** | `src/llmcapa/data/openai.json` |
| **Method** | Official OpenAI model detail pages and pricing page (Markdown endpoints) |
| **SSR issue** | None. The `.md` documentation endpoints are parsed directly. |
| **Limitations** | Fields absent from official documentation remain unknown; existing legacy records are preserved. |
| **Script** | `scripts/_update_openai.py` |

## Azure AI Foundry (Azure OpenAI + Direct from Azure)

| Item | Detail |
|---|---|
| **Data file** | `src/llmcapa/data/azure_foundry.json` |
| **Method** | Playwright scraping of `https://ai.azure.com/catalog/models` |
| **SSR issue** | **Yes.** The first page (top 51 models by popularity) is SSR'd directly into HTML. These models are **not** accessible via the `asset-gallery/v1.0/models` API. Clicking "Next" triggers the API for pages 2+. |
| **Affected models** | The most popular models (e.g. `gpt-5.6-sol`, `gpt-5.6-luna`, `gpt-5.6-terra`, `gpt-5.4-mini`, `gpt-5.4-nano`) are on page 1 and invisible to API-only scrapers. |
| **Workaround** | The script scrapes the first page's DOM for model names, then visits each model's detail page individually for metadata. |
| **Script** | `scripts/_scrape_azure_catalog.py`, `scripts/_fetch_azure_catalog.py` |

## Ollama

| Item | Detail |
|---|---|
| **Data file** | `src/llmcapa/data/ollama.json` |
| **Method** | Internal Ollama API (`/api/tags` via `ollama list` command) |
| **SSR issue** | None for scraping. The web UI at `ollama.com/library` is SSR with 236 models on the initial page, but the internal API returns all models (`~1,638` as of 2026). |
| **Limitations** | Only includes models available through the Ollama CLI/library. No community forks. |
| **Script** | N/A (collected via `ollama list`). |

## HuggingFace

| Item | Detail |
|---|---|
| **Data file** | `src/llmcapa/data/huggingface.json` |
| **Method** | HuggingFace REST API (`https://huggingface.co/api/models`) |
| **SSR issue** | The web UI (`huggingface.co/models`) uses SSR with URL-based pagination (`?p=0..99`, 30 models/page). This could theoretically miss models on pages >100. However, the **REST API** uses cursor-based pagination which accesses **all models** without limitation, so there is no SSR issue for API scrapers. |
| **Filter** | Models across all `pipeline_tag` values with >= 1,000 downloads are collected. |
| **Metadata limit** | Context window, max tokens, and modality information are **not available** from the API. Defaults are used. |
| **Script** | `scripts/_scrape_huggingface.py` |

## Modellix

| Item | Detail |
|---|---|
| **Data files** | `src/llmcapa/data/modellix.json`, `src/llmcapa/data/modellix_media.json` |
| **LLM source** | Official Modellix LLM catalog at `https://www.modellix.ai/llm` |
| **Media source** | Official documentation index at `https://docs.modellix.ai/llms.txt` and linked model pages |
| **Snapshot** | 29 LLM records and 178 media-model records as of 2026-09-10 |
| **Model IDs** | Upstream provider prefixes are preserved, for example `kling/kling-v3-t2v`; the catalog provider is `modellix`. |
| **Metadata limit** | Media models may not publish token-oriented context windows or pricing. Unknown values remain `0`/`null`; modalities and official source URLs are retained in `extra`. |

## Inception

| Item | Detail |
|---|---|
| **Data file** | `src/llmcapa/data/inception.json` |
| **Method** | Official Inception model API and documentation |
| **Script** | `scripts/_update_inception.py` |
| **Coverage** | Mercury 2, Mercury 2.5, and Mercury Edit 2; structured-output and FIM/Edit metadata are kept separately. |

## Mistral

| Item | Detail |
|---|---|
| **Data file** | `src/llmcapa/data/mistral.json` |
| **Method** | Official model cards at `https://docs.mistral.ai/models` (static HTML, no browser) plus the official pricing page `https://docs.mistral.ai/inference/pricing` |
| **Card format** | The current cards carry the facts in dedicated markup: license/status badges after the H1, copyable API-id chips (primary id, aliases, version), labelled spec rows (input/output modality icons, context window, max output, price rows), and a Features tab listing the supported features. |
| **Pricing** | Token prices come from the card's own price rows when present; cards without price rows (e.g. Mistral 5 Nano / Flash) are filled from the pricing page. Cached-input prices are stored in `extra.cached_input_per_1m`. Specialty units (`/Min`, `/1000 Pages`, `/M Chars`) are read from the cards only. |
| **Failure policy** | If the pricing page cannot be fetched or yields no token prices, the update aborts instead of silently keeping or dropping prices. |
| **Script** | `scripts/_scrape_mistral.py`, `scripts/_update_mistral.py` |

## Other Providers

| Provider | Method | SSR issue |
|---|---|---|
| Baseten | Model APIs catalog; authenticated refresh (`BASETEN_API_KEY`), initial snapshot from official docs | None |
| DeepInfra | Public Models List API (text-generation and embedding records) | None |
| Nebius Token Factory | Public `models_info` catalog API | None |
| Sakura AI Engine | Official product tables; upstream model cards for selected context windows | Sakura deployment limits are not published; upstream values are marked in `extra` |
| Anthropic | API | None |
| Google (Gemini) | API | None |
| DeepSeek | Web scraping | None |
| xAI (Grok) | API | None |
| Moonshot (Kimi) | Web scraping | None |
| NVIDIA | API | None |
| Novita | API | None |
| Qwen | Web scraping | None |
| Together AI | Web scraping | None |

---

## Summary of SSR Issues

Only **Azure AI Foundry** has a meaningful SSR issue where popular models are hidden
from the API. All other providers use standard APIs or pagination that can be
iterated without gaps.

For HuggingFace, while the web UI has SSR pagination, the official REST API
provides complete access and is the recommended data source.
