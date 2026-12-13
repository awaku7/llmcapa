from __future__ import annotations

import json

from scripts._structured_capability_postprocess import apply


def test_structured_postprocess_merges_master_profile_ref(tmp_path) -> None:
    catalog = {
        "models": [
            {
                "provider": "foundry-local",
                "model_id": "qwen3-embedding-0.6b",
                "input_modalities": ["text"],
                "output_modalities": ["embedding"],
                "embedding": 1,
            }
        ]
    }
    (tmp_path / "foundry_local.json").write_text(json.dumps(catalog), encoding="utf-8")

    apply(tmp_path)

    updated = json.loads((tmp_path / "foundry_local.json").read_text(encoding="utf-8"))
    embedding = updated["models"][0]["embedding"]
    assert isinstance(embedding, dict)
    assert embedding["embedding"] is True


def test_structured_postprocess_preserves_documented_fields(tmp_path) -> None:
    documented = {
        "accepts_file": True,
        "input_formats": ["pdf", "txt"],
        "input_mime_types": ["application/pdf", "text/plain"],
        "status": "documented",
        "source_url": "https://platform.claude.com/docs/en/build-with-claude/pdf-support",
        "max_pages": 100,
    }
    catalog = {
        "models": [
            {
                "provider": "anthropic",
                "model_id": "claude-opus-4-5",
                "input_modalities": ["text", "image", "file"],
                "output_modalities": ["text"],
                "document": dict(documented),
                "extra": {},
            }
        ]
    }
    (tmp_path / "anthropic.json").write_text(json.dumps(catalog), encoding="utf-8")

    apply(tmp_path)

    updated = json.loads((tmp_path / "anthropic.json").read_text(encoding="utf-8"))
    result = updated["models"][0]["document"]
    for key, value in documented.items():
        assert result[key] == value
