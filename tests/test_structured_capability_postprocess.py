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
