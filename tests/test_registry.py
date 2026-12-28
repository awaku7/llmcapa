"""Tests for llmcapa registry and data files."""

import hashlib
import json
import os
import sys
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import llmcapa
import llmcapa.registry as registry_module
from llmcapa import Capability, ModelNotFoundError
from llmcapa.hf_overlay import expand_hf_overlay, is_hf_overlay
from llmcapa.registry import Registry

DATA_DIR = Path(__file__).resolve().parents[1] / "src" / "llmcapa" / "data"

REQUIRED_KEYS = {"provider", "model_id", "context_window", "max_output_tokens"}


_RECORDS_CACHE: dict = {}


def _all_records(path):
    # Catalog files never change during a test run; several tests walk
    # every record of every file, and the overlay files expand the full
    # Hugging Face catalog, so parse and expand each file only once.
    if path not in _RECORDS_CACHE:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if is_hf_overlay(payload):
            source = json.loads(
                (DATA_DIR / "huggingface.json").read_text(encoding="utf-8")
            )
            payload = expand_hf_overlay(source, payload)
        _RECORDS_CACHE[path] = [(path.name, record) for record in payload["models"]]
    yield from _RECORDS_CACHE[path]


# ----------------------------------------------------------------------
# data schema
# ----------------------------------------------------------------------
def test_data_files_exist():
    assert list(DATA_DIR.glob("*.json")), "no bundled data files"


def test_canonical_model_id_is_not_dropped_by_an_earlier_alias():
    registry = Registry()
    registry._loaded = True
    alias_model = Capability.from_dict(
        {
            "provider": "huggingface",
            "model_id": "org/model-snapshot",
            "context_window": 0,
            "max_output_tokens": 0,
            "aliases": ["native-model-id"],
        }
    )
    native_model = Capability.from_dict(
        {
            "provider": "native-provider",
            "model_id": "native-model-id",
            "context_window": 0,
            "max_output_tokens": 0,
        }
    )

    registry.register(alias_model)
    registry.register(native_model)

    assert {cap.model_id for cap in registry.list_models()} == {
        "org/model-snapshot",
        "native-model-id",
    }


def test_missing_capabilities_inherit_from_nearest_same_provider_prefix():
    registry = Registry()
    registry._loaded = True
    records = [
        {
            "provider": "sample-provider",
            "model_id": "org/model",
            "input_modalities": ["text", "image"],
            "output_modalities": ["text"],
            "context_window": 10000,
            "max_output_tokens": 2000,
            "supports_vision": True,
            "supports_function_calling": True,
            "supports_streaming": False,
            "pricing": {"input_per_1m": 5.0, "output_per_1m": 10.0},
        },
        {
            "provider": "sample-provider",
            "model_id": "org/model-v2",
            # Explicit values on an intermediate model override the root.
            "input_modalities": ["text"],
            "supports_vision": False,
            "context_window": 0,
            "max_output_tokens": 0,
            "pricing": {"input_per_1m": 2.0, "output_per_1m": 4.0},
        },
        {
            "provider": "sample-provider",
            "model_id": "org/model-v2-legal",
            # An explicit child value is preserved; missing fields inherit.
            "supports_function_calling": False,
            "pricing": {"input_per_1m": 3.0, "output_per_1m": 6.0},
        },
        {
            "provider": "other-provider",
            "model_id": "org/model-v2-legal",
            # Identical ID prefix from a different provider is not a parent.
        },
        {
            "provider": "sample-provider",
            "model_id": "org/modelv2-legal",
            # A mere character prefix without a segment boundary is not a base.
        },
    ]
    registry._load_json_text(json.dumps(records))
    registry._inherit_registered_models()

    derived = registry.get("org/model-v2-legal", provider="sample-provider")
    assert derived.input_modalities == ["text"]
    assert derived.output_modalities == ["text"]
    assert derived.context_window == 10000
    assert derived.max_output_tokens == 2000
    assert derived.supports_vision is False
    assert derived.supports_function_calling is False
    assert derived.supports_streaming is False
    assert derived.pricing["input_per_1m"] == 3.0
    assert derived.extra["capability_inheritance"]["base_model"] == "org/model-v2"

    unrelated = registry.get("org/model-v2-legal", provider="other-provider")
    assert unrelated.input_modalities == ["text"]
    assert unrelated.context_window == 0
    assert unrelated.supports_vision is False

    partial_prefix = registry.get("org/modelv2-legal", provider="sample-provider")
    assert partial_prefix.context_window == 0
    assert partial_prefix.input_modalities == ["text"]

    matching = registry.find(provider="sample-provider", vision=True)
    assert {cap.model_id for cap in matching} == {"org/model"}


@pytest.mark.parametrize(
    "path", sorted(DATA_DIR.glob("*.json")), ids=lambda path: path.name
)
def test_record_schema(path):
    for fname, record in _all_records(path):
        identity = f"{fname}: {record.get('model_id')}"
        missing = REQUIRED_KEYS - set(record)
        assert not missing, f"{identity}: missing {missing}"

        context_window = record["context_window"]
        assert (
            isinstance(context_window, int) and context_window >= 0
        ), f"{identity}: invalid context_window={context_window!r}"
        # Some bundled records may have max_output_tokens=0 when the provider
        # does not publish a reliable limit.
        max_output_tokens = record["max_output_tokens"]
        assert (
            isinstance(max_output_tokens, int) and max_output_tokens >= 0
        ), f"{identity}: invalid max_output_tokens={max_output_tokens!r}"
        # must round-trip through Capability
        try:
            cap = Capability.from_dict(record)
        except Exception as exc:
            raise AssertionError(f"{identity}: Capability.from_dict failed") from exc
        assert cap.model_id == record["model_id"], f"{identity}: model ID changed"


@pytest.mark.parametrize("field", ["context_window", "max_output_tokens"])
def test_record_schema_invalid_limit_identifies_model(monkeypatch, field):
    record = {
        "provider": "test",
        "model_id": "broken-model",
        "context_window": 1024,
        "max_output_tokens": 128,
    }
    record[field] = -1
    monkeypatch.setattr(
        sys.modules[__name__],
        "_all_records",
        lambda path: iter([("sample.json", record)]),
    )
    with pytest.raises(
        AssertionError, match=f"sample.json: broken-model: invalid {field}"
    ):
        test_record_schema(Path("sample.json"))


def test_record_schema_parse_exception_identifies_model(monkeypatch):
    record = {
        "provider": "test",
        "model_id": "broken-model",
        "context_window": 1024,
        "max_output_tokens": 128,
    }
    monkeypatch.setattr(
        sys.modules[__name__],
        "_all_records",
        lambda path: iter([("sample.json", record)]),
    )

    def invalid_capability(_record):
        raise ValueError("malformed metadata")

    monkeypatch.setattr(Capability, "from_dict", invalid_capability)
    with pytest.raises(
        AssertionError, match="sample.json: broken-model: Capability.from_dict failed"
    ) as exc_info:
        test_record_schema(Path("sample.json"))
    assert isinstance(exc_info.value.__cause__, ValueError)


def test_no_plural_modality_spellings_in_bundled_catalogs():
    # The catalog vocabulary is singular: "embedding" / "decision".
    # Some sources spell them "embeddings" / "decisions"; updaters
    # normalize those spellings before writing, and this guards the
    # bundled data against the plurals coming back.
    for path in sorted(DATA_DIR.glob("*.json")):
        for _, record in _all_records(path):
            for side in ("input_modalities", "output_modalities"):
                values = record.get(side) or []
                assert (
                    "embeddings" not in values
                ), f"{path.name}:{record['model_id']} {side} uses 'embeddings'"
                assert (
                    "decisions" not in values
                ), f"{path.name}:{record['model_id']} {side} uses 'decisions'"


def test_no_duplicate_model_ids_within_each_provider_file():
    # The same model can be offered by multiple providers.  Provider-scoped
    # lookups are deterministic; unscoped lookups intentionally have no
    # guaranteed precedence when IDs overlap.
    for path in sorted(DATA_DIR.glob("*.json")):
        seen = set()
        for _, record in _all_records(path):
            mid = record["model_id"].lower()
            assert mid not in seen, f"duplicate model_id {mid} within {path.name}"
            seen.add(mid)


# ----------------------------------------------------------------------
# lookup
# ----------------------------------------------------------------------
def test_get_by_id():
    cap = llmcapa.get("gpt-5.2")
    assert cap.provider == "openai"
    assert cap.context_window > 0


def test_get_by_alias():
    cap = llmcapa.get("gpt-5.2-2025-12-11")
    assert cap.model_id == "gpt-5.2"


def test_rosalind_models_are_bundled_as_approval_gated_pricing_only_records():
    research = llmcapa.get("gpt-rosalind-research", provider="openai")
    discovery = llmcapa.get("gpt-rosalind-discovery", provider="openai")

    assert research.model_id == "gpt-rosalind-research"
    assert discovery.model_id == "gpt-rosalind-discovery"
    assert research.extra["required_approval"] is True
    assert research.extra["spec_status"] == "pricing_only"
    assert research.extra["cached_input_per_1m"] == 0.5
    assert research.pricing == {
        "input_per_1m": 5.0,
        "output_per_1m": 25.0,
        "currency": "USD",
    }
    assert research.supports("responses_api") is None


def test_particle_ai_provider_models_are_bundled_and_provider_scoped():
    particle = llmcapa.get("particle-1", provider="particle-ai")
    assert particle is not None
    assert particle.model_id == "particle-ai/particle-1"
    assert particle.context_window == 1_048_576
    assert particle.max_output_tokens == 1_048_576
    assert particle.pricing["currency"] == "USD"
    assert isinstance(particle.pricing["input_per_1m"], (int, float))
    assert isinstance(particle.extra["cached_input_per_1m"], (int, float))
    assert llmcapa.get("particle-1", provider="particle").model_id == (
        "particle-ai/particle-1"
    )

    models = llmcapa.list_models(provider="particle-ai")
    assert {model.model_id for model in models} == {
        "particle-ai/particle-1",
        "deepseek-ai/deepseek-v41-flash-1017",
        "glm-5.3-flash",
        "moonshotai/kimi-k3.1-pro",
    }
    assert "particle-ai" in llmcapa.providers()


def test_fish_audio_provider_models_are_bundled_and_provider_scoped():
    models = llmcapa.list_models(provider="fish-audio")
    assert len(models) == 12
    assert all(cap.provider == "fish-audio" for cap in models)
    assert llmcapa.list_models(provider="fish") == models
    assert llmcapa.list_models(provider="fishaudio") == models

    s3 = llmcapa.get("s3-pro", provider="fish-audio")
    # TTS is billed per UTF-8 byte, not per token or character.
    assert s3.pricing is None
    assert s3.extra["price_per_1m_bytes"] == 15.0
    assert s3.supports("speech_generation")
    assert not s3.supports("audio_output")
    assert s3.audio is not None and s3.audio.voice_cloning is True

    free = llmcapa.get("s3-pro-free", provider="fish")
    assert free.extra["price_per_1m_bytes"] == 0.0

    stt = llmcapa.get("transcribe-2-pro", provider="fish-audio")
    assert stt.extra["price_per_hour"] == 0.06
    assert stt.audio is not None and stt.audio.transcription is True
    assert stt.audio.diarization is True

    realtime = llmcapa.get("realtime-1-mini", provider="fish-audio")
    assert realtime.supports_chat_completion
    assert realtime.pricing["input_per_1m"] == 1.0
    assert realtime.extra["audio_output_per_1m"] == 20.0
    assert realtime.extra["price_per_session_hour"] == 1.2

    for retired_model in ("s1", "transcribe-1"):
        with pytest.raises(ModelNotFoundError):
            llmcapa.get(retired_model, provider="fish-audio")


def test_elevenlabs_provider_models_are_bundled_and_provider_scoped():
    models = llmcapa.list_models(provider="elevenlabs")
    assert len(models) == 31
    assert all(cap.provider == "elevenlabs" for cap in models)
    assert llmcapa.list_models(provider="eleven-labs") == models

    v4 = llmcapa.get("eleven_v4", provider="elevenlabs")
    # TTS is billed per character: $0.08 per 1,000 characters.
    assert v4.pricing is None
    assert v4.extra["price_per_1m_chars"] == 80.0
    assert v4.supports("speech_generation")
    assert v4.audio is not None and v4.audio.voice_cloning is True

    # No published API price: the record carries no price at all.
    v1 = llmcapa.get("eleven_multilingual_v1", provider="elevenlabs")
    assert "price_per_1m_chars" not in v1.extra

    scribe = llmcapa.get("scribe_v3", provider="elevenlabs")
    assert scribe.extra["price_per_hour"] == 0.20
    assert scribe.audio is not None and scribe.audio.transcription is True

    changer = llmcapa.get("eleven_voice_changer_v1_multilingual", provider="elevenlabs")
    assert changer.model_id == "eleven_multilingual_sts_v2"

    realtime = llmcapa.get("eleven_realtime_v1_mini", provider="elevenlabs")
    assert realtime.pricing["output_per_1m"] == 6.0
    assert realtime.extra["price_per_minute"] == 0.08

    for retired_model in ("eleven_text_to_sound_v2", "music_v1"):
        with pytest.raises(ModelNotFoundError):
            llmcapa.get(retired_model, provider="elevenlabs")


def test_get_unknown():
    with pytest.raises(ModelNotFoundError):
        llmcapa.get("this-model-does-not-exist")


def test_numeric_fallback_does_not_cross_major_generation():
    """Missing Gemini 3 IDs must not silently resolve to Gemini 2.5."""
    with pytest.raises(ModelNotFoundError):
        llmcapa.get("gemini-3-flash")


def test_providers():
    p = llmcapa.providers()
    assert isinstance(p, list)
    assert len(p) > 10
    assert "openai" in p
    assert "mdx-maas" in p
    assert "cloudflare-workers-ai" in p
    assert "vllm" in p
    assert "novita" in p
    assert "fish-audio" in p
    assert "elevenlabs" in p


def test_list_all():
    models = llmcapa.list_models()
    assert len(models) > 100


def test_list_by_provider():
    models = llmcapa.list_models(provider="openai")
    assert all(c.provider.lower() == "openai" for c in models)
    assert len(models) > 10


def test_list_novita():
    models = llmcapa.list_models(provider="novita")
    assert all(c.provider.lower() == "novita" for c in models)
    assert len(models) >= 60


def test_list_modellix():
    models = llmcapa.list_models(provider="modellix")
    assert len(models) >= 20
    assert all(c.provider == "modellix" for c in models)
    cap = llmcapa.get("openai/gpt-5.6-sol", provider="modellix")
    assert cap.context_window == 1050000
    assert llmcapa.get("~openai/gpt-latest", provider="modellix").model_id == (
        "openai/gpt-6-astra"
    )


def test_vllm_catalog_uses_static_huggingface_metadata():
    models = llmcapa.list_models(provider="vllm")
    assert len(models) >= 3000
    assert all(cap.provider == "vllm" for cap in models)
    assert llmcapa.list_models(provider="v-llm") == models
    assert llmcapa.list_models(provider="VLLM") == models

    cap = llmcapa.get("Qwen/Qwen2.5-1.5B-Instruct", provider="vllm")
    assert cap.context_window == 0  # not specified in the bundled HF metadata
    assert cap.max_output_tokens == 0
    assert cap.supports_chat_completion is True
    assert cap.supports_streaming is True
    assert cap.supports_responses_api is True
    assert cap.supports_json_mode is True
    assert cap.supports_json_schema is True
    assert cap.extra["metadata_source"] == "huggingface"
    assert cap.extra["endpoints"][0]["base_url"] == "http://localhost:8000/v1"


def test_dynamic_huggingface_fetch_queries_all_pipeline_tasks(monkeypatch):
    registry = Registry()
    # This test exercises the mocked remote fetch only; do not load every
    # bundled catalog just to fetch into a fresh registry.
    registry._loaded = True
    requests_seen = []
    payload = json.dumps(
        [
            {
                "modelId": "Qwen/Qwen3.6-35B-A3B",
                "pipeline_tag": "image-text-to-text",
                "config": {"max_position_embeddings": 262144},
            },
            {"modelId": "org/image-generator", "pipeline_tag": "text-to-image"},
        ]
    ).encode("utf-8")

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self):
            return payload

    def fake_urlopen(request, *, context, timeout):
        requests_seen.append((request.full_url, context, timeout))
        return Response()

    monkeypatch.setattr(registry_module.urllib.request, "urlopen", fake_urlopen)

    assert registry.fetch_huggingface(limit=7) == 2
    assert len(requests_seen) == 1
    assert "pipeline_tag=" not in requests_seen[0][0]
    assert "limit=7" in requests_seen[0][0]
    assert registry.get("Qwen/Qwen3.6-35B-A3B", provider="Qwen").input_modalities == [
        "text",
        "image",
    ]
    assert registry.get("org/image-generator", provider="org").output_modalities == [
        "image"
    ]


def test_dynamic_huggingface_fetch_follows_next_links_by_default(monkeypatch):
    registry = Registry()
    # Keep the test isolated from the unrelated bundled catalog snapshots.
    registry._loaded = True
    requests_seen = []
    progress = []
    next_url = (
        "https://huggingface.co/api/models?sort=downloads&direction=-1"
        "&limit=100&cursor=page-two"
    )
    payloads = [
        [{"id": "org/image-classifier", "pipeline_tag": "image-classification"}],
        [{"id": "org/audio-generator", "pipeline_tag": "text-to-audio"}],
    ]

    class Response:
        def __init__(self, payload, link=""):
            self.payload = json.dumps(payload).encode("utf-8")
            self.headers = {"Link": link}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self):
            return self.payload

    def fake_urlopen(request, *, context, timeout):
        requests_seen.append((request.full_url, context, timeout))
        page = len(requests_seen) - 1
        return Response(
            payloads[page], f'<{next_url}>; rel="next"' if page == 0 else ""
        )

    monkeypatch.setattr(registry_module.urllib.request, "urlopen", fake_urlopen)

    assert registry.fetch_huggingface(progress_callback=progress.append) == 2
    assert len(requests_seen) == 2
    assert "limit=100" in requests_seen[0][0]
    assert requests_seen[1][0] == next_url
    assert registry.get("org/image-classifier", provider="org").input_modalities == [
        "image"
    ]
    assert registry.get("org/audio-generator", provider="org").output_modalities == [
        "audio"
    ]
    assert any("2 page(s)" in message for message in progress)
    assert progress[-1] == "Registered 2 of 2 HuggingFace models"


def test_dynamic_huggingface_retries_rate_limits_with_exponential_backoff(monkeypatch):
    registry = Registry()
    # Keep the test isolated from the unrelated bundled catalog snapshots.
    registry._loaded = True
    progress = []
    sleeps = []
    attempts = []
    payload = json.dumps(
        [{"id": "org/retried-image-model", "pipeline_tag": "image-classification"}]
    ).encode("utf-8")

    class Response:
        def __init__(self):
            self.headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self):
            return payload

    def fake_urlopen(request, *, context, timeout):
        attempts.append(request.full_url)
        if len(attempts) < 3:
            raise HTTPError(
                request.full_url,
                429,
                "Too Many Requests",
                {"Retry-After": "0"},
                BytesIO(),
            )
        return Response()

    monkeypatch.setattr(registry_module.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(registry_module.time, "sleep", sleeps.append)

    assert registry.fetch_huggingface(limit=1, progress_callback=progress.append) == 1
    assert len(attempts) == 3
    assert sleeps == [1.0, 2.0]
    assert any("retry 1/5 in 1s" in message for message in progress)
    assert registry.get("org/retried-image-model", provider="org") is not None


def test_dynamic_huggingface_mapping_recognizes_multimodal_and_nontext_tasks():
    registry = Registry()
    qwen = registry._map_huggingface_record(
        {
            "id": "Qwen/Qwen3.6-35B-A3B",
            "pipeline_tag": "image-text-to-text",
            "config": {"max_position_embeddings": 262144},
        }
    )
    assert qwen.input_modalities == ["text", "image"]
    assert qwen.output_modalities == ["text"]
    assert qwen.supports_vision is True
    assert qwen.supports_chat_completion is True
    assert qwen.supports_function_calling is None

    image_gen = registry._map_huggingface_record(
        {"id": "org/image-gen", "pipeline_tag": "text-to-image"}
    )
    assert image_gen.input_modalities == ["text"]
    assert image_gen.output_modalities == ["image"]

    asr = registry._map_huggingface_record(
        {"id": "org/asr", "pipeline_tag": "automatic-speech-recognition"}
    )
    assert asr.input_modalities == ["audio"]
    assert asr.output_modalities == ["text"]
    assert asr.supports_chat_completion is False


def test_qwen36_huggingface_record_is_searchable_through_local_backends():
    hf = llmcapa.get("Qwen/Qwen3.6-35B-A3B", provider="huggingface")
    assert hf.context_window == 262144
    assert hf.max_output_tokens == 0
    assert hf.input_modalities == ["text", "image", "video"]
    assert hf.supports_vision is True

    vllm = llmcapa.get("qwen3.6", provider="vllm")
    assert vllm.model_id == "Qwen/Qwen3.6-35B-A3B"
    assert vllm.supports_responses_api is True
    assert vllm.supports_chat_completion is True
    assert vllm.extra["official_vllm_recipe_url"] == (
        "https://recipes.vllm.ai/Qwen/Qwen3.6-35B-A3B"
    )
    assert vllm in llmcapa.search("qwen3.6", provider="vllm")

    ollama = llmcapa.get("qwen3-vl:8b", provider="ollama")
    assert ollama.supports_responses_api is True
    assert ollama.supports_json_mode is True
    assert ollama.supports_json_schema is True
    assert ollama.extra["responses_api_min_version"] == "0.13.3"
    assert ollama.extra["responses_api_stateful"] is False

    for provider in ("llama-cpp", "lmstudio"):
        local = llmcapa.get("Qwen/Qwen3.6-35B-A3B", provider=provider)
        assert local.input_modalities == ["text", "image", "video"]
        if provider == "lmstudio":
            assert local.supports_responses_api is True
            assert local.supports_json_schema is True
            assert local.extra["responses_api_stateful"] is True
            assert local.extra["structured_output_model_dependent"] is True
            assert local.extra["responses_api_source"] == (
                "https://lmstudio.ai/docs/developer/openai-compat/responses"
            )


def test_modellix_media_catalog():
    models = llmcapa.list_models(provider="modellix")
    media = llmcapa.get("alibaba/qwen-image-3-0-pro", provider="modellix")
    assert len(models) >= 200
    assert media.supports("image_output")
    assert media.extra["gateway_base_url"] == "https://api.modellix.ai"
    assert media.extra["media_model_type"] == "text-to-image"


def test_cloudflare_workers_ai_catalog_and_aliases():
    models = llmcapa.list_models(provider="cloudflare-workers-ai")
    assert len(models) >= 50
    assert all(cap.provider == "cloudflare-workers-ai" for cap in models)
    assert llmcapa.list_models(provider="cloudflare") == models
    assert llmcapa.list_models(provider="workers-ai") == models

    gpt_oss = llmcapa.get("@cf/openai/gpt-oss-20b", provider="cloudflare")
    assert gpt_oss.context_window == 128000
    assert gpt_oss.supports_chat_completion
    assert gpt_oss.supports_function_calling
    assert gpt_oss.supports_responses_api

    embedding = llmcapa.get("@cf/baai/bge-m3", provider="cloudflare")
    assert embedding.supports("embedding_output")

    image_model = llmcapa.get(
        "@cf/black-forest-labs/flux-1-schnell", provider="cloudflare"
    )
    assert image_model.supports("image_output")


def test_mdx_maas_catalog_and_provider_aliases():
    models = llmcapa.list_models(provider="mdx-maas")
    # The official model page grows as new models are added.
    assert len(models) >= 7
    assert all(cap.provider == "mdx-maas" for cap in models)
    assert llmcapa.list_models(provider="mdx.MaaS") == models
    assert llmcapa.list_models(provider="mdx") == models
    assert llmcapa.list_models(provider="mdxmaas") == models

    cap = llmcapa.get("llm-jp/llm-jp-4.1-32b-a3b-thinking", provider="mdx-maas")
    assert cap.supports_chat_completion
    assert cap.supports_reasoning
    assert not cap.supports_responses_api
    assert cap.context_window == 65_536  # deployed limit from the official model page
    assert cap.extra["api_base_url"] == "https://api.maas.mdx1.jp/v1"


def test_mdx_maas_documented_multimodal_and_tool_capabilities():
    gemma = llmcapa.get("google/gemma-4-31B-it-qat-w4a16-ct", provider="mdx-maas")
    assert gemma.supports("image_input")
    assert gemma.supports_function_calling

    qwen = llmcapa.get("Qwen/Qwen3.6-27B-FP8", provider="mdx-maas")
    assert qwen.supports("video_input")
    assert qwen.extra["api_availability"]["may_require_cold_start"]

    ocr = llmcapa.get("deepseek-ai/DeepSeek-OCR-2", provider="mdx-maas")
    assert ocr.supports("image_input")
    assert ocr.extra["api_availability"]["batch"]


def test_modellix_provider_alias():
    assert llmcapa.list_models(provider="modellix-ai") == llmcapa.list_models(
        provider="modellix"
    )


def test_find():
    results = llmcapa.find(supports_vision=True, min_context_window=100000)
    assert len(results) > 0
    for r in results:
        assert r.context_window >= 100000
        assert r.supports("vision")


def test_search():
    results = llmcapa.search("gpt-4o", provider="openai")
    assert len(results) > 0
    assert any("gpt-4o" in r.model_id for r in results)


def test_search_novita():
    results = llmcapa.search("deepseek", provider="novita")
    assert len(results) > 0


def test_search_provider_optional():
    """provider may be omitted; results span multiple providers."""
    results = llmcapa.search("gpt-4o", limit=50)
    assert len(results) > 0
    providers = {r.provider for r in results}
    assert len(providers) >= 1


def test_search_provider_scoped_not_flat_index():
    """search must use provider-scoped index, not first-wins flat _models.

    azure gpt-4o is often shadowed by openai in the flat index; list_models
    still finds it, so search(provider=azure) must too.
    """
    listed = llmcapa.list_models(provider="azure")
    azure_gpt = [c for c in listed if c.model_id.lower().startswith("gpt-4o")]
    if not azure_gpt:
        # data may not include azure gpt-4o; skip soft
        return
    results = llmcapa.search("gpt-4o", provider="azure")
    assert len(results) > 0
    assert all(
        c.provider.lower() in {"azure", "azure-openai"} or "azure" in c.provider.lower()
        for c in results
    )
    assert any("gpt-4o" in c.model_id.lower() for c in results)


def test_search_provider_alias():
    """provider aliases (e.g. grok -> xai) work for search filters."""
    via_alias = llmcapa.search("grok", provider="grok", limit=20)
    via_canon = llmcapa.search("grok", provider="xai", limit=20)
    assert len(via_alias) == len(via_canon)
    assert {c.model_id for c in via_alias} == {c.model_id for c in via_canon}


def test_register_and_get():
    from llmcapa import Capability

    cap = Capability(
        provider="test",
        model_id="test-model",
        context_window=1024,
        max_output_tokens=512,
    )
    llmcapa.register(cap)
    retrieved = llmcapa.get("test-model")
    assert retrieved.context_window == 1024


# ----------------------------------------------------------------------
# provider-scoped get()
# ----------------------------------------------------------------------
def test_get_with_provider():
    """get(model_id, provider=...) should return the provider-specific version."""
    cap = llmcapa.get("deepseek/deepseek-v3.2-exp", provider="novita")
    assert cap.provider == "novita"
    assert cap.context_window == 163840


def test_get_without_provider_returns_first():
    """get(model_id) without provider should return the first-registered version."""
    cap = llmcapa.get("gpt-5.2")
    # the native openai record should win over the gateway/host copies
    assert cap.provider == "openai"


def test_provider_native_id_overrides_huggingface_alias() -> None:
    registry = Registry()
    registry._loaded = True
    registry.register(
        Capability(
            provider="huggingface",
            model_id="community/gpt-5.6-sol",
            aliases=["gpt-5.6-sol"],
        )
    )
    native = Capability(
        provider="openai",
        model_id="gpt-5.6-sol",
        aliases=["gpt-5.6"],
        supports_reasoning_mode=True,
        reasoning_mode_values=["standard", "pro"],
    )
    registry.register(native)

    assert registry.get("gpt-5.6-sol").provider == "openai"
    assert registry.get("gpt-5.6").provider == "openai"
    assert registry.get("gpt-5.6-sol", provider="openai").provider == "openai"


def test_get_with_provider_alias() -> None:
    """get(model_id, provider='bedrock') should resolve to amazon provider."""
    cap = llmcapa.get("nova-pro-v1", provider="bedrock")
    assert cap.provider == "amazon"
    assert cap.context_window == 300000


def test_get_with_provider_normalization() -> None:
    """azure_openai is accepted but reports canonical azure-foundry."""
    cap = llmcapa.get("gpt-4o", provider="azure_openai")
    assert cap.provider == "azure-foundry"
    assert cap.context_window > 0  # 131072 as of latest data


def test_google_gemini_provider_alias_and_strict_scope(monkeypatch) -> None:
    """Gemini aliases resolve only to the requested native catalog."""
    monkeypatch.setattr(
        llmcapa.default_registry(),
        "fetch_github_catalog",
        lambda provider, cache_ttl=86400, ref="main", write_bundled=True: 0,
    )
    assert llmcapa.get("gemini-2.5-flash", provider="google").provider == "google"
    assert llmcapa.get("gemini-2.5-flash", provider="gemini").provider == "google"
    assert llmcapa.get("gemini-2.5-flash", provider="vertex-ai").provider == "vertex-ai"
    assert llmcapa.get("gemini-2.5-flash", provider="vertexai").provider == "vertex-ai"
    assert llmcapa.get("muse-glimmer-30b", provider="meta").provider == "meta"
    assert llmcapa.get("muse-glimmer-30b", provider="meta-llama").provider == "meta"

    for model_id, provider in (
        ("gemini-2.5-flash", "meta"),
        ("gemini-2.5-flash", "openai"),
        ("gpt-4o", "meta"),
    ):
        with pytest.raises(ModelNotFoundError):
            llmcapa.get(model_id, provider=provider)

    assert (
        llmcapa.get("google/gemini-2.5-flash-lite", provider="openrouter").provider
        == "openrouter"
    )

    via_alias = llmcapa.list_models(provider="gemini")
    via_canonical = llmcapa.list_models(provider="google")
    assert via_alias == via_canonical
    assert any(c.model_id == "gemini-2.5-flash" for c in via_alias)
    assert any(
        c.model_id == "gemini-2.5-flash"
        for c in llmcapa.search("gemini-2.5-flash", provider="gemini")
    )


def test_find_model_across_providers() -> None:
    """find_model returns all (provider, Capability) tuples for a model_id."""
    results = llmcapa.find_model("gpt-5.2")
    assert len(results) >= 1
    providers_found = {p for p, _ in results}
    assert "openai" in providers_found
    assert all(c.model_id.lower() == "gpt-5.2" for _, c in results)


def test_list_models_with_alias() -> None:
    """list_models(provider='bedrock') should include amazon models."""
    models = llmcapa.list_models(provider="bedrock")
    assert all(c.provider == "amazon" for c in models)
    assert len(models) > 0


def test_load_extra_json(tmp_path) -> None:
    """load_extra should register models from an external JSON file."""
    extra_json = tmp_path / "extra_models.json"
    extra_json.write_text(
        '{"models": [{"provider": "custom", "model_id": "my-model", '
        '"context_window": 8192, "max_output_tokens": 2048}]}',
        encoding="utf-8",
    )
    count = llmcapa.load_extra(str(extra_json))
    assert count == 1
    cap = llmcapa.get("my-model")
    assert cap.provider == "custom"
    assert cap.context_window == 8192


def test_find_by_model_id_from_registry() -> None:
    """Registry.find_by_model_id returns results from multiple providers."""
    reg = Registry()
    reg._loaded = True
    reg.register(Capability(provider="openai", model_id="gpt-4o"))
    reg.register(Capability(provider="openrouter", model_id="gpt-4o"))
    results = reg.find_by_model_id("gpt-4o")
    assert {provider for provider, _ in results} == {"openai", "openrouter"}


def test_new_providers_registered() -> None:
    """New native providers are loaded from bundled JSON files."""
    p = llmcapa.providers()
    assert "sakura" in p, "sakura.json was not loaded into providers()"
    assert "huggingface" in p, "huggingface.json was not loaded into providers()"
    assert "fal" in p, "fal.json was not loaded into providers()"


def test_fal_model_inventory_is_queryable() -> None:
    models = llmcapa.list_models(provider="fal")
    assert models
    first = models[0]
    assert first.provider == "fal"
    assert first.model_id
    assert first.extra["official_source"].startswith("https://fal.ai/")


def test_fal_provider_aliases_resolve_to_the_native_catalog() -> None:
    models = llmcapa.list_models(provider="fal")
    assert models
    for alias in ("fal-ai", "fal.ai"):
        alias_models = llmcapa.list_models(provider=alias)
        assert [model.model_id for model in alias_models] == [
            model.model_id for model in models
        ]
        assert llmcapa.get(models[0].model_id, provider=alias).provider == "fal"


def test_new_provider_models_accessible() -> None:
    """A model from the current Sakura catalog is accessible via get()."""
    sakura_model_id = "パブリックプレビューモデル Weblab-MedLLM-gpt-oss-120b"
    sakura = llmcapa.get(sakura_model_id, provider="sakura")
    assert sakura.provider == "sakura"
    assert sakura.model_id == sakura_model_id

    # The Hugging Face catalog now includes the newly published diffusion LLM.
    # Context length is not returned by the HF models API, so unknown (0) is valid.
    hf = llmcapa.get("Diffuspace/Clover-35B-A3B-Preview", provider="huggingface")
    assert hf.provider == "huggingface"
    assert hf.context_window == 0
    assert "diffusion" in hf.extra["huggingface_tags"]
    assert llmcapa.get(hf.model_id, provider="huggingface").provider == "huggingface"


def test_provider_alias_hf_resolves_to_huggingface() -> None:
    """provider='hf' should resolve to huggingface via alias."""
    expected_first = llmcapa.list_models(provider="huggingface")[0]
    cap = llmcapa.get(expected_first.model_id, provider="hf")
    assert cap.provider == "huggingface"
    assert cap.model_id == expected_first.model_id


def test_provider_alias_does_not_duplicate_existing_provider_catalog() -> None:
    models = llmcapa.list_models(provider="qwen")
    model_ids = [model.model_id.lower() for model in models]
    assert len(model_ids) == len(set(model_ids))
    assert all(model.provider == "qwen" for model in models)


def test_provider_alias_alibaba_dashscope_to_qwen() -> None:
    """provider='alibaba' / 'dashscope' should resolve to qwen."""
    for alias in ("alibaba", "dashscope"):
        models = llmcapa.list_models(provider=alias)
        model_ids = [model.model_id.lower() for model in models]
        assert len(model_ids) == len(set(model_ids))
        cap = llmcapa.get("qwen3-32b", provider=alias)
        assert cap.provider in (
            "qwen",
            "alibaba",
        ), f"expected qwen or alibaba, got {cap.provider}"
        assert cap.model_id.lower() == "qwen3-32b"


def test_provider_alias_lmstudio_variants() -> None:
    """provider='lm-studio' / 'lm_studio' should resolve to lmstudio."""
    for alias in ("lm-studio", "lm_studio", "lmstudio"):
        models = llmcapa.list_models(provider=alias)
        assert models, f"no models for provider alias {alias!r}"
        assert all(c.provider == "lmstudio" for c in models)
        cap = llmcapa.get("microsoft/phi-4-mini", provider=alias)
        assert cap.provider == "lmstudio"
        assert cap.model_id == "microsoft/phi-4-mini"


def test_data_from_bundled_json_not_hardcoded() -> None:
    """Verify data comes from JSON files, not hardcoded definitions.

    Create a Registry, load bundled data, and check that models from
    the newly added sakura.json and huggingface.json are present.
    This proves the generic JSON loading mechanism works.
    """
    reg = Registry()
    reg._ensure_loaded()
    # sakura.json and huggingface.json are regular JSON files in the data dir
    # that are loaded by _load_bundled() which iterates all *.json files.
    # These providers were NOT in the original codebase - they only exist
    # because we added JSON files.
    sakura_models = reg.list_models(provider="sakura")
    assert len(sakura_models) > 0
    # Check a model that is actually present in the current Sakura snapshot.
    current_sakura_model = "パブリックプレビューモデル Weblab-MedLLM-gpt-oss-120b"
    assert any(
        m.model_id == current_sakura_model for m in sakura_models
    ), f"{current_sakura_model} should be in sakura models"

    hf_models = reg.list_models(provider="huggingface")
    assert len(hf_models) > 1  # now contains real models from HF API
    assert all(
        m.provider == "huggingface" for m in hf_models
    ), "huggingface models should all carry provider=huggingface"


def test_together_provider():
    import llmcapa

    # together が providers リストに含まれる
    provs = llmcapa.providers()
    assert "together" in provs, "together should be in providers list"

    # プロバイダーエイリアスで検索
    for alias in ("together", "together-ai", "togethercomputer"):
        models = llmcapa.list_models(provider=alias)
        assert all(c.provider == "together" for c in models)

    # 全モデル数
    all_models = llmcapa.list_models(provider="together")
    assert len(all_models) >= 90, "should have 90+ together models"


def test_fetch_github_catalog_downloads_selected_provider_without_user_override(
    tmp_path, monkeypatch
):
    from io import BytesIO

    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    cap = Capability(
        provider="xai",
        model_id="grok-github-cache-test",
        context_window=8192,
        max_output_tokens=1024,
    )
    response_data = json.dumps({"models": [cap.to_dict()]}).encode("utf-8")
    requests = []

    def fake_urlopen(request, context=None, timeout=None):
        requests.append(request.full_url)
        return BytesIO(response_data)

    monkeypatch.setattr("llmcapa.registry.urllib.request.urlopen", fake_urlopen)

    registry = Registry()
    # The mocked refresh needs only the catalog-to-file mapping, not all models.
    registry._loaded = True
    registry._catalog_files_by_provider = {"xai": {"xai.json"}}

    registered = registry.fetch_github_catalog("grok", write_bundled=False)
    assert registered >= 1
    assert registry.get("grok-github-cache-test", provider="xai").context_window == 8192
    request_count = len(requests)
    assert request_count >= 1
    assert any(url.endswith("/src/llmcapa/data/xai.json") for url in requests)
    user_catalogs = tmp_path / ".llmcapa" / "catalogs" / "github"
    assert not list(user_catalogs.glob("*.json"))

    cached_registry = Registry()
    cached_registry._loaded = True
    cached_registry._catalog_files_by_provider = {"xai": {"xai.json"}}
    assert (
        cached_registry.fetch_github_catalog("xai", write_bundled=False) == registered
    )
    assert cached_registry.get("grok-github-cache-test", provider="xai")
    assert len(requests) == request_count


def test_fetch_github_catalog_rejects_unknown_provider_and_unsafe_ref():
    registry = Registry()
    # These checks exercise validation/error paths; no bundled data is needed.
    registry._loaded = True
    with pytest.raises(ValueError, match="No bundled GitHub catalog"):
        registry.fetch_github_catalog("not-a-provider")
    with pytest.raises(ValueError, match="valid branch"):
        registry.fetch_github_catalog("openai", ref="../main")


def test_bundled_catalog_writer_replaces_json_atomically(tmp_path, monkeypatch):
    destination = tmp_path / "xai.json"
    destination.write_text('{"models": []}', encoding="utf-8")
    monkeypatch.setattr("llmcapa.registry.resources.files", lambda package: tmp_path)
    registry = Registry()
    updated_json = '{"models": [{"provider": "xai", "model_id": "new-model"}]}'

    backup_dir = tmp_path / "backups"
    assert registry._write_bundled_catalog_files(
        {"xai.json": updated_json}, backup_dir=backup_dir
    )

    assert destination.read_text(encoding="utf-8") == updated_json
    assert (
        json.loads(destination.read_text(encoding="utf-8"))["models"][0]["model_id"]
        == "new-model"
    )
    backups = list(backup_dir.glob("xai.json.*.bak"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == '{"models": []}'
    assert not list(tmp_path.glob("*.tmp"))


def test_persistent_user_catalog_is_not_loaded_by_new_registry(tmp_path, monkeypatch):
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(registry_module.Path, "home", lambda: tmp_path)
    bundled_dir = tmp_path / "bundled"
    bundled_dir.mkdir()
    (bundled_dir / "xai.json").write_text(
        json.dumps({"models": [{"provider": "xai", "model_id": "bundled-baseline"}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        registry_module.resources, "files", lambda _package: bundled_dir
    )
    capability = Capability(
        provider="xai",
        model_id="persistent-user-catalog-model",
        context_window=4096,
        max_output_tokens=512,
    )
    registry = Registry()
    registry._ensure_loaded()
    override_dir = tmp_path / ".llmcapa" / "catalogs" / "github"
    override_dir.mkdir(parents=True)
    (override_dir / "legacy-override.json").write_text(
        json.dumps(
            {
                "source": "https://github.com/awaku7/llmcapa",
                "ref": "main",
                "providers": ["xai"],
                "models": [capability.to_dict()],
            }
        ),
        encoding="utf-8",
    )

    restarted_registry = Registry()
    with pytest.raises(ModelNotFoundError):
        restarted_registry.get("persistent-user-catalog-model", provider="xai")


def test_older_github_cache_does_not_override_newer_bundled_catalog(
    tmp_path, monkeypatch
) -> None:
    """A stale provider snapshot must not replace a newer bundled correction."""
    import llmcapa.registry as registry_module

    bundled_path = DATA_DIR / "openrouter.json"
    bundled = json.loads(bundled_path.read_text(encoding="utf-8"))
    record = next(
        model
        for model in bundled["models"]
        if model.get("model_id") == "typesafe/jev-1.13"
    )
    stale_record = json.loads(json.dumps(record))
    stale_record["decision"]["endpoints"] = [
        "https://openrouter.ai/api/alpha/decisions",
        "https://api.typesafe.ai/v1/systemone",
    ]

    cache_home = tmp_path
    cache_dir = cache_home / ".llmcapa" / "github_catalog_cache"
    cache_dir.mkdir(parents=True)
    cache_key = hashlib.sha256(b"main\0openrouter.json").hexdigest()
    cache_path = cache_dir / f"{cache_key}.json"
    cache_path.write_text(
        json.dumps(
            {
                "ref": "main",
                "providers": ["openrouter"],
                "files": {
                    "openrouter.json": json.dumps({"models": [stale_record]}),
                },
            }
        ),
        encoding="utf-8",
    )
    bundled_mtime = bundled_path.stat().st_mtime
    os.utime(cache_path, (bundled_mtime - 1, bundled_mtime - 1))

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: cache_home))
    monkeypatch.setattr(registry_module.time, "time", lambda: bundled_mtime + 30)

    bundled_bytes = bundled_path.read_bytes()
    registry = Registry()
    # Supply only the bundled OpenRouter row needed to verify stale-cache safety.
    registry._loaded = True
    registry._catalog_files_by_provider = {"openrouter": {"openrouter.json"}}
    registry.register(Capability.from_dict(record))
    assert registry.fetch_github_catalog("openrouter") == 1
    cap = registry.get("typesafe/jev-1.13", provider="openrouter")

    assert cap.decision is not None
    assert cap.decision.endpoints == tuple(record["decision"]["endpoints"])
    assert bundled_path.read_bytes() == bundled_bytes
    assert not list((cache_home / ".llmcapa" / "catalogs" / "github").glob("*.json"))


def test_concurrent_first_load_does_not_miss_models():
    """A get() racing the first catalog load must wait, not miss.

    _ensure_loaded used to mark the registry loaded before the load had
    finished, so a concurrent lookup saw empty indexes and raised
    ModelNotFoundError for a model that exists.
    """
    import threading
    import time

    registry = Registry()
    original_load = registry._load_bundled

    def slow_load():
        time.sleep(0.3)
        original_load()

    registry._load_bundled = slow_load

    results = {}

    def lookup(name, delay):
        if delay:
            time.sleep(delay)
        try:
            results[name] = registry.get("gpt-6-luna", provider="openai").model_id
        except Exception as exc:  # noqa: BLE001
            results[name] = f"{type(exc).__name__}: {exc}"

    first = threading.Thread(target=lookup, args=("first", 0))
    second = threading.Thread(target=lookup, args=("second", 0.05))
    first.start()
    second.start()
    first.join()
    second.join()

    assert results == {"first": "gpt-6-luna", "second": "gpt-6-luna"}
