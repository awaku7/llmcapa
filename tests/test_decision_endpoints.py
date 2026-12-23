"""Decision API endpoint and protocol metadata tests."""

import importlib.util
import json
from pathlib import Path

import llmcapa
from llmcapa import Capability

DATA_DIR = Path(__file__).resolve().parents[1] / "src" / "llmcapa" / "data"
SCRIPTS = str(Path(__file__).resolve().parents[1] / "scripts")
UPDATER_SPEC = importlib.util.spec_from_file_location(
    "_update_openrouter_for_tests", Path(SCRIPTS) / "_update_openrouter.py"
)
assert UPDATER_SPEC is not None and UPDATER_SPEC.loader is not None
openrouter_updater = importlib.util.module_from_spec(UPDATER_SPEC)
UPDATER_SPEC.loader.exec_module(openrouter_updater)


PERPLEXITY_DECIDER = "pplx-decider-v1.1-27b"
OPENROUTER_ALPHA_DECISION_MODELS = {
    "cloudflare/clef",
    "cloudflare/clef-flash",
    "jaredpalmer/kev-4b",
    "openai/gpt-6-luna-decisions",
    "respan/span-01",
    "respan/span-01-lite",
    "upstage/solar-decide",
    "upstage/solar-decide-flash",
}


def test_google_gemini_decision_model_has_decisions_endpoint_and_metadata():
    cap = llmcapa.get("gemini-decision-1", provider="google")

    assert cap.provider == "google"
    assert cap.context_window == 262144
    assert cap.max_output_tokens == 0
    assert cap.input_modalities == ["text", "image", "audio", "video", "file"]
    assert cap.output_modalities == ["decision"]
    assert cap.supports("decision_output") is True
    assert cap.supports_chat_completion is False
    assert cap.decision is not None
    assert cap.decision.question_kinds == ("noul", "choice", "score")
    assert cap.decision.max_questions == 1000
    assert cap.decision.max_total_tokens == 262144
    assert cap.decision.endpoints == (
        "https://generativelanguage.googleapis.com/v1beta/decisions",
    )
    assert cap.decision.extra["endpoint_protocol"] == "google-gemini-decisions-v1beta"
    assert cap.document is not None
    assert cap.document.input_formats == ("pdf",)


def test_perplexity_decision_model_has_explicit_endpoint_and_schema_metadata():
    cap = llmcapa.get(PERPLEXITY_DECIDER, provider="perplexity")

    assert cap.output_modalities == ["decision"]
    assert cap.supports("decision_output") is True
    assert cap.decision is not None
    assert cap.decision.decision is True
    assert cap.decision.question_kinds == ("noul", "choice", "score")
    assert cap.decision.endpoints == ("https://api.perplexity.ai/v1/decisions",)
    assert cap.decision.extra["endpoint_protocol"] == "perplexity-decisions-v1"
    assert cap.decision.extra["systemone_schema_compatible"] is True
    assert cap.decision.extra["typesafe_sdk_compatibility"] == "not-documented"


def test_microsoft_decision_1_is_registered_from_azure_foundry():
    cap = llmcapa.get("Microsoft-Decision-1", provider="microsoft")

    assert cap.provider == "microsoft"
    assert cap.context_window == 32768
    assert cap.input_modalities == ["text"]
    assert cap.output_modalities == ["decision"]
    assert cap.supports("decision_output") is True
    assert cap.supports_chat_completion is False
    assert cap.decision is not None
    assert cap.decision.question_kinds == ("noul", "choice", "score")
    assert cap.decision.endpoints == (
        "https://{azure_endpoint}/providers/microsoft/v1/systemone",
    )


def test_openrouter_decision_routes_have_explicit_gateway_endpoints():
    payload = json.loads((DATA_DIR / "openrouter.json").read_text(encoding="utf-8"))
    models = {
        record["model_id"]: Capability.from_dict(record)
        for record in payload["models"]
        if record["model_id"] in OPENROUTER_ALPHA_DECISION_MODELS
    }

    assert set(models) == OPENROUTER_ALPHA_DECISION_MODELS
    for cap in models.values():
        assert cap.output_modalities == ["decision"]
        assert cap.supports("decision_output") is True
        assert cap.decision is not None
        assert cap.decision.decision is True
        assert cap.decision.endpoints == ("https://openrouter.ai/api/alpha/decisions",)
        assert cap.decision.extra["endpoint_protocol"] == "openrouter-alpha-decisions"


def test_openrouter_refresh_retires_curated_decision_route_missing_from_api():
    # Policy (2026-12-20): a curated route absent from the successfully
    # fetched listing is retired, not retained. It is carried one last
    # time marked deprecated so the refresh pipeline drops it and
    # records the tombstone.
    model_id = "cloudflare/clef"
    previous = {
        model_id: {
            "model_id": model_id,
            "decision": {"decision": True},
            "deprecated": False,
            "extra": {"source": "https://openrouter.ai/api/v1/models"},
        }
    }

    retired = openrouter_updater.retire_missing_curated_decision_routes(
        [], previous, checked_at="2026-12-20"
    )

    assert retired[0]["model_id"] == model_id
    assert retired[0]["deprecated"] is True
    assert retired[0]["extra"]["not_listed_in_current_provider_refresh"] is True
    assert retired[0]["extra"]["provider_refresh_checked_at"] == "2026-12-20"


def test_openai_native_decisions_api_endpoint_is_distinguished():
    payload = json.loads((DATA_DIR / "openai.json").read_text(encoding="utf-8"))
    record = next(
        item for item in payload["models"] if item["model_id"] == "gpt-6-luna"
    )
    cap = Capability.from_dict(record)

    assert cap.decision.endpoints == ("https://api.openai.com/v1/decisions",)
    assert cap.decision.extra["endpoint_protocol"] == "openai-decisions-v1"
    assert cap.decision.extra["systemone_schema_compatible"] is False


def test_openrouter_jev_exposes_both_documented_api_surfaces():
    payload = json.loads((DATA_DIR / "openrouter.json").read_text(encoding="utf-8"))
    record = next(
        item for item in payload["models"] if item["model_id"] == "typesafe/jev-1.13"
    )
    cap = Capability.from_dict(record)

    assert cap.decision.endpoints == (
        "https://openrouter.ai/api/alpha/decisions",
        "https://openrouter.ai/api/v1/systemone",
    )
    assert cap.decision.extra["typesafe_sdk_compatibility"] is True


def test_openrouter_updater_preserves_decision_endpoint_metadata():
    raw = {
        "id": "openai/gpt-6-luna-decisions",
        "name": "OpenAI: GPT-6 Luna (decisions)",
        "context_length": 262144,
        "architecture": {
            "input_modalities": ["text", "image"],
            "output_modalities": ["decisions"],
        },
        "supported_parameters": [],
        "top_provider": {"context_length": 262144, "max_completion_tokens": 0},
        "pricing": {"prompt": 0.00000002, "completion": 0.0},
    }

    cap = Capability.from_dict(openrouter_updater.map_model(raw))
    assert cap.output_modalities == ["decision"]
    assert cap.decision is not None
    assert cap.decision.endpoints == ("https://openrouter.ai/api/alpha/decisions",)
    assert cap.decision.extra["upstream_endpoint"] == (
        "https://api.openai.com/v1/decisions"
    )
    assert cap.decision.extra["upstream_protocol"] == "openai-decisions-v1"


def test_together_tev1_route_maps_to_chat_completions_not_decisions_api():
    # This route is no longer present in the current OpenRouter catalog.
    # Exercise its retained route metadata with a synthetic API record
    # rather than requiring a retired model to remain bundled.
    raw = {
        "id": "togethercomputer/tev1-4b-experimental",
        "name": "Together Computer: Tev1 4B Experimental",
        "context_length": 32768,
        "architecture": {
            "input_modalities": ["text"],
            "output_modalities": ["decisions"],
        },
        "supported_parameters": [],
        "top_provider": {"context_length": 32768, "max_completion_tokens": 8},
        "pricing": {"prompt": 0.0, "completion": 0.0},
    }
    cap = Capability.from_dict(openrouter_updater.map_model(raw))

    assert cap.output_modalities == ["decision"]
    assert cap.decision is not None
    assert cap.decision.decision is True
    assert (
        cap.decision.extra["endpoint_protocol"] == "openai-compatible-chat-completions"
    )
    assert cap.decision.endpoints == ("https://openrouter.ai/api/v1/chat/completions",)
    assert cap.decision.extra["systemone_schema_compatible"] is False
