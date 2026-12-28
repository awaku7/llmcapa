"""Regression tests for guarded catalog refresh and diff reports."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import _scrape_huggingface as hf_scraper
import refresh_catalogs as refresh
from provider_updates import sambanova
from provider_updates._catalog_io import compact_json_file


def _catalog(*ids: str) -> dict:
    return {
        "models": [{"model_id": model_id, "context_window": 100} for model_id in ids]
    }


def test_model_index_rejects_empty_and_duplicate_catalogs():
    with pytest.raises(ValueError, match="no models"):
        refresh.model_index({"models": []})
    with pytest.raises(ValueError, match="duplicate"):
        refresh.model_index(_catalog("a", "a"))
    with pytest.raises(ValueError, match="duplicate"):
        refresh.model_index(_catalog("Model-A", "model-a"))
    with pytest.raises(ValueError, match="model_id"):
        refresh.model_index({"models": [{"model_id": ""}]})


def test_case_only_model_id_change_preserves_known_limits():
    previous = _catalog("Model-A")
    previous["models"][0]["max_output_tokens"] = 20
    updated = _catalog("model-a")
    updated["models"][0]["context_window"] = 0
    updated["models"][0]["max_output_tokens"] = 0

    assert refresh.unlisted_model_ids(previous, updated) == []
    assert refresh.preserve_known_capabilities(previous, updated) == 1
    refresh.validate_refreshed_catalog(previous, updated)
    assert len(updated["models"]) == 1
    assert updated["models"][0]["context_window"] == 100
    assert updated["models"][0]["max_output_tokens"] == 20

    diff = refresh.compare_catalogs(previous, updated)
    assert diff["added"] == diff["removed"] == []
    assert "model_id" in diff["modified"]["model-a"]


def test_model_diff_lists_added_removed_and_nested_modified_fields():
    previous = _catalog("one", "two")
    previous["models"][0]["pricing"] = {"input_per_1m": 1, "currency": "USD"}
    new = _catalog("one", "three")
    new["models"][0]["pricing"] = {"input_per_1m": 2, "currency": "USD"}
    diff = refresh.compare_catalogs(previous, new)
    assert diff == {
        "added": ["three"],
        "removed": ["two"],
        "modified": {"one": ["pricing.input_per_1m"]},
    }


def test_model_order_does_not_count_as_a_change():
    previous = _catalog("one", "two")
    updated = {"models": list(reversed(previous["models"]))}
    assert refresh.compare_catalogs(previous, updated) == {
        "added": [],
        "removed": [],
        "modified": {},
    }


def test_mass_deletion_is_rejected():
    previous = _catalog(*(f"model-{i}" for i in range(20)))
    updated = _catalog("model-1", "model-2")
    with pytest.raises(ValueError, match="suspicious deletion"):
        refresh.compare_catalogs(previous, updated)


def test_mass_deletion_is_allowed_when_every_removed_id_is_explicitly_allowed():
    previous = _catalog(*(f"model-{i}" for i in range(20)))
    updated = _catalog("model-1", "model-2")
    allowed_removals = set(refresh.unlisted_model_ids(previous, updated))

    diff = refresh.compare_catalogs(
        previous, updated, allowed_removals=allowed_removals
    )

    assert set(diff["removed"]) == allowed_removals


def test_mass_deletion_with_unallowed_removal_is_rejected():
    previous = _catalog(*(f"model-{i}" for i in range(20)))
    updated = _catalog("model-1", "model-2")
    allowed_removals = set(refresh.unlisted_model_ids(previous, updated))
    allowed_removals.remove("model-0")

    with pytest.raises(ValueError, match="suspicious deletion"):
        refresh.compare_catalogs(
            previous, updated, allowed_removals=allowed_removals
        )


def test_mass_deletion_can_be_allowed_for_selection_catalogs():
    previous = _catalog(*(f"model-{i}" for i in range(20)))
    updated = _catalog("model-1", "model-2")
    diff = refresh.compare_catalogs(previous, updated, allow_mass_removal=True)
    assert len(diff["removed"]) == 18


def test_unlisted_model_ids_keep_original_case():
    previous = _catalog("Kept", "Gone-1")
    updated = _catalog("kept")
    assert refresh.unlisted_model_ids(previous, updated) == ["Gone-1"]
    assert refresh.unlisted_model_ids(previous, previous) == []


def test_absence_retirement_limit_scales_with_catalog_size():
    def catalog_of(size):
        return _catalog(*(f"model-{i}" for i in range(size)))

    # The floor lets tiny catalogs retire a couple of models at once.
    assert refresh.absence_retirement_limit(catalog_of(3)) == 2
    assert refresh.absence_retirement_limit(catalog_of(10)) == 2
    # Above that, one fifth of the catalog per refresh.
    assert refresh.absence_retirement_limit(catalog_of(20)) == 4
    assert refresh.absence_retirement_limit(catalog_of(100)) == 20


def test_absence_retirement_brake_names_the_breakdown():
    previous = _catalog(*(f"model-{i}" for i in range(10)))
    # At the limit the brake stays off.
    refresh.check_absence_retirement_brake(
        "example", previous, ["a", "b"], dropped_ids=[], swept_ids=[]
    )
    with pytest.raises(ValueError, match="absence-retirement limit of 2"):
        refresh.check_absence_retirement_brake(
            "example",
            previous,
            ["a", "b", "c"],
            dropped_ids=["d"],
            swept_ids=["e"],
        )
    with pytest.raises(ValueError, match="deprecated drops: 1"):
        refresh.check_absence_retirement_brake(
            "example",
            previous,
            ["a", "b", "c"],
            dropped_ids=["d"],
            swept_ids=[],
        )


def test_provider_filename_special_cases():
    assert refresh.catalog_filename("azure-foundry") == "azure_foundry.json"
    assert refresh.catalog_filename("foundry-local") == "foundry_local.json"
    assert refresh.catalog_filename("llama-cpp") == "llama_cpp.json"
    assert refresh.catalog_filename("openrouter") == "openrouter.json"


@pytest.mark.parametrize(
    ("original_newline", "expected_newline"),
    [(b"\n", b"\n"), (b"\r\n", b"\r\n"), (b"\r", b"\r")],
)
def test_preserve_line_endings_keeps_original_catalog_style(
    tmp_path, original_newline, expected_newline
):
    path = tmp_path / "catalog.json"
    path.write_bytes(original_newline.join((b"{", b'  "models": []', b"}")))
    original = path.read_bytes()

    # Simulate a Windows updater writing CRLF regardless of the source file.
    path.write_bytes(b'{\r\n  "models": []\r\n}\r\n')
    refresh.preserve_line_endings(path, original)

    expected = expected_newline.join((b"{", b'  "models": []', b"}", b""))
    assert path.read_bytes() == expected


def test_catalog_json_is_compact_and_preserves_all_fields(tmp_path):
    catalog = _catalog("model-1")
    catalog["models"][0]["extra"] = {"tags": ["unicode-日本語", "verified"]}
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")

    compact_json_file(path)

    serialized = path.read_bytes()
    assert serialized == refresh.serialize_json(catalog).encode("utf-8")
    assert json.loads(serialized) == catalog
    assert b"\n" not in serialized[:-1]


def test_run_provider_compacts_updater_output_for_any_provider(tmp_path, monkeypatch):
    monkeypatch.setattr(refresh, "ROOT", tmp_path)
    data_dir = tmp_path / "src" / "llmcapa" / "data"
    data_dir.mkdir(parents=True)
    catalog_path = data_dir / "google.json"
    previous = _complete_catalog()
    catalog_path.write_bytes(refresh.serialize_json(previous).encode("utf-8"))
    updated = json.loads(json.dumps(previous))
    updated["models"][0]["context_window"] = 2048

    class FakeProcess:
        def wait(self, timeout=None):
            catalog_path.write_text(
                json.dumps(updated, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            return 0

    monkeypatch.setattr(refresh, "DATA_DIR", data_dir)
    monkeypatch.setattr(
        refresh.subprocess, "Popen", lambda *_args, **_kwargs: FakeProcess()
    )
    monkeypatch.setattr(
        refresh, "unstaged_files", lambda: {"src/llmcapa/data/google.json"}
    )
    monkeypatch.setattr(refresh, "restore_unstaged", lambda: None)
    monkeypatch.setattr(refresh.subprocess, "run", lambda *_args, **_kwargs: None)

    result = refresh.run_provider(
        "google", timeout_seconds=1, log_directory=tmp_path / "logs"
    )

    assert result["status"] == "updated"
    contents = catalog_path.read_bytes()
    assert contents == refresh.serialize_json(updated).encode("utf-8")
    assert json.loads(contents) == updated


def _run_google_refresh(tmp_path, monkeypatch, previous, updated, returncode=0):
    """Run the google refresh against a fake updater process."""
    monkeypatch.setattr(refresh, "ROOT", tmp_path)
    data_dir = tmp_path / "src" / "llmcapa" / "data"
    data_dir.mkdir(parents=True)
    catalog_path = data_dir / "google.json"
    original_bytes = refresh.serialize_json(previous).encode("utf-8")
    catalog_path.write_bytes(original_bytes)
    retired_path = tmp_path / "retired_models.json"
    monkeypatch.setattr(refresh, "RETIRED_MODELS_PATH", retired_path)

    class FakeProcess:
        def wait(self, timeout=None):
            if updated is not None:
                catalog_path.write_text(
                    json.dumps(updated, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            return returncode

    monkeypatch.setattr(refresh, "DATA_DIR", data_dir)
    monkeypatch.setattr(
        refresh.subprocess, "Popen", lambda *_args, **_kwargs: FakeProcess()
    )
    monkeypatch.setattr(
        refresh, "unstaged_files", lambda: {"src/llmcapa/data/google.json"}
    )
    monkeypatch.setattr(refresh, "restore_unstaged", lambda: None)
    added = []
    monkeypatch.setattr(
        refresh.subprocess, "run", lambda args, **_kwargs: added.append(args)
    )
    result = refresh.run_provider(
        "google", timeout_seconds=1, log_directory=tmp_path / "logs"
    )
    return result, catalog_path, retired_path, added, original_bytes


def _complete_rows(*model_ids):
    row = _complete_catalog()["models"][0]
    return {
        "models": [
            json.loads(json.dumps({**row, "model_id": model_id}))
            for model_id in model_ids
        ]
    }


def test_run_provider_retires_models_absent_from_updater_output(tmp_path, monkeypatch):
    previous = _complete_rows("model-1", "model-2")
    updated = _complete_rows("model-1")

    result, catalog_path, retired_path, added, _ = _run_google_refresh(
        tmp_path, monkeypatch, previous, updated
    )

    assert result["status"] == "updated"
    assert result["changes"]["removed"] == ["model-2"]
    remaining = json.loads(catalog_path.read_text(encoding="utf-8"))
    assert [row["model_id"] for row in remaining["models"]] == ["model-1"]
    # The absence retirement lands in the same tombstone file and format
    # as the deprecated route.
    assert json.loads(retired_path.read_text(encoding="utf-8")) == {
        "google": ["model-2"]
    }
    assert ["git", "add", "--", "scripts/retired_models.json"] in added


def test_run_provider_failed_updater_retires_nothing(tmp_path, monkeypatch):
    previous = _complete_rows("model-1", "model-2")

    result, catalog_path, retired_path, _, original_bytes = _run_google_refresh(
        tmp_path, monkeypatch, previous, None, returncode=1
    )

    assert result["status"] == "failed"
    assert "updater exited with code 1" in result["reason"]
    assert catalog_path.read_bytes() == original_bytes
    assert not retired_path.exists()


def test_run_provider_absence_brake_stops_a_partial_listing(tmp_path, monkeypatch):
    previous = _complete_rows(*(f"model-{i}" for i in range(10)))
    updated = _complete_rows(*(f"model-{i}" for i in range(4)))

    result, _, retired_path, _, _ = _run_google_refresh(
        tmp_path, monkeypatch, previous, updated
    )

    assert result["status"] == "failed"
    assert "absence-retirement limit of 2" in result["reason"]
    assert "deprecated drops: 0" in result["reason"]
    assert not retired_path.exists()


def test_run_provider_huggingface_removal_rebases_overlays(tmp_path, monkeypatch):
    monkeypatch.setattr(refresh, "ROOT", tmp_path)
    data_dir = tmp_path / "src" / "llmcapa" / "data"
    data_dir.mkdir(parents=True)
    monkeypatch.setattr(refresh, "DATA_DIR", data_dir)

    def hf_row(model_id):
        row = _complete_catalog()["models"][0]
        row["model_id"] = model_id
        row["provider"] = "huggingface"
        return row

    previous = {"models": [hf_row("org/a"), hf_row("org/b")]}
    hf_path = data_dir / "huggingface.json"
    hf_path.write_bytes(refresh.serialize_json(previous).encode("utf-8"))

    local_rows = json.loads(json.dumps(previous))
    for row in local_rows["models"]:
        row["provider"] = "vllm"
        row["context_window"] = 2048
    overlay = refresh.pack_hf_overlay(previous, local_rows, provider="vllm")
    overlay_path = data_dir / "vllm.json"
    overlay_path.write_bytes(refresh.serialize_json(overlay).encode("utf-8"))

    updated = {"models": [hf_row("org/a"), hf_row("org/c")]}

    class FakeProcess:
        def wait(self, timeout=None):
            hf_path.write_text(
                json.dumps(updated, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            # The real HF updater rebases overlays as part of its save.
            hf_scraper.rebase_overlay_files(data_dir, updated)
            return 0

    monkeypatch.setattr(
        refresh.subprocess, "Popen", lambda *_args, **_kwargs: FakeProcess()
    )
    monkeypatch.setattr(
        refresh,
        "unstaged_files",
        lambda: {
            "src/llmcapa/data/huggingface.json",
            "src/llmcapa/data/vllm.json",
        },
    )
    monkeypatch.setattr(refresh, "restore_unstaged", lambda: None)
    staged = []
    monkeypatch.setattr(
        refresh.subprocess,
        "run",
        lambda args, **_kwargs: staged.append(args[-1]),
    )

    result = refresh.run_provider(
        "huggingface", timeout_seconds=1, log_directory=tmp_path / "logs"
    )

    assert result["status"] == "updated"
    assert "src/llmcapa/data/vllm.json" in staged
    expanded = refresh.load_catalog(overlay_path)
    by_id = {row["model_id"]: row for row in expanded["models"]}
    assert sorted(by_id) == ["org/a", "org/c"]
    assert by_id["org/a"]["context_window"] == 2048


def test_scraper_rebase_overlay_files_leaves_valid_overlays_alone(tmp_path):
    def hf_row(model_id):
        row = _complete_catalog()["models"][0]
        row["model_id"] = model_id
        row["provider"] = "huggingface"
        return row

    source = {"models": [hf_row("org/a"), hf_row("org/b")]}
    local_rows = json.loads(json.dumps(source))
    for row in local_rows["models"]:
        row["provider"] = "vllm"
    overlay = refresh.pack_hf_overlay(source, local_rows, provider="vllm")
    overlay_path = tmp_path / "vllm.json"
    overlay_path.write_bytes(refresh.serialize_json(overlay).encode("utf-8"))

    assert hf_scraper.rebase_overlay_files(tmp_path, source) == []
    shrunk = {"models": [hf_row("org/a")]}
    assert hf_scraper.rebase_overlay_files(tmp_path, shrunk) == ["vllm.json"]
    rebased = json.loads(overlay_path.read_text(encoding="utf-8"))
    expanded = refresh.expand_hf_overlay(shrunk, rebased)
    assert [row["model_id"] for row in expanded["models"]] == ["org/a"]


_OLD_MASTERS = 'HUGGINGFACE_TAGS: tuple[str, ...] = (\n    "alpha",\n    "beta",\n)\n'
_NEW_MASTERS = (
    "HUGGINGFACE_TAGS: tuple[str, ...] = (\n"
    '    "alpha",\n    "beta",\n    "gamma",\n)\n'
)


def test_master_tags_must_be_append_only():
    refresh.validate_master_tags_append_only(_NEW_MASTERS, _OLD_MASTERS)
    refresh.validate_master_tags_append_only(_OLD_MASTERS, _OLD_MASTERS)
    with pytest.raises(ValueError, match="append-only"):
        refresh.validate_master_tags_append_only(
            _OLD_MASTERS.replace('"beta"', '"changed"'), _OLD_MASTERS
        )
    with pytest.raises(ValueError, match="append-only"):
        refresh.validate_master_tags_append_only(
            'HUGGINGFACE_TAGS: tuple[str, ...] = (\n    "alpha",\n)\n',
            _OLD_MASTERS,
        )


def test_resume_accepts_staged_master_table():
    refresh.validate_staged_catalogs(
        {"src/llmcapa/_masters.py"}, allow_staged_catalogs=True
    )


def test_resume_accepts_staged_retired_models_file():
    refresh.validate_staged_catalogs(
        {"scripts/retired_models.json"}, allow_staged_catalogs=True
    )
    with pytest.raises(ValueError, match="unrelated staged changes"):
        refresh.validate_staged_catalogs(
            {"scripts/unrelated.py"}, allow_staged_catalogs=True
        )


def _run_provider_with_fake_updater(tmp_path, monkeypatch, provider, filename, touched):
    monkeypatch.setattr(refresh, "ROOT", tmp_path)
    data_dir = tmp_path / "src" / "llmcapa" / "data"
    data_dir.mkdir(parents=True)
    catalog_path = data_dir / filename
    previous = _complete_catalog()
    catalog_path.write_bytes(refresh.serialize_json(previous).encode("utf-8"))
    updated = json.loads(json.dumps(previous))
    updated["models"][0]["context_window"] = 2048

    class FakeProcess:
        def wait(self, timeout=None):
            catalog_path.write_text(
                json.dumps(updated, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            return 0

    monkeypatch.setattr(refresh, "DATA_DIR", data_dir)
    monkeypatch.setattr(
        refresh.subprocess, "Popen", lambda *_args, **_kwargs: FakeProcess()
    )
    monkeypatch.setattr(refresh, "unstaged_files", lambda: set(touched))
    monkeypatch.setattr(refresh, "restore_unstaged", lambda: None)
    added = []
    monkeypatch.setattr(
        refresh.subprocess,
        "run",
        lambda args, **_kwargs: added.append(args),
    )
    result = refresh.run_provider(
        provider, timeout_seconds=1, log_directory=tmp_path / "logs"
    )
    return result, added


def test_run_provider_stages_master_table_with_huggingface_catalog(
    tmp_path, monkeypatch
):
    masters_path = tmp_path / "src" / "llmcapa" / "_masters.py"
    masters_path.parent.mkdir(parents=True, exist_ok=True)
    masters_path.write_text(_NEW_MASTERS, encoding="utf-8")
    monkeypatch.setattr(refresh, "staged_masters_source", lambda: _OLD_MASTERS)

    result, added = _run_provider_with_fake_updater(
        tmp_path,
        monkeypatch,
        "huggingface",
        "huggingface.json",
        {"src/llmcapa/data/huggingface.json", "src/llmcapa/_masters.py"},
    )

    assert result["status"] == "updated"
    assert ["git", "add", "--", "src/llmcapa/data/huggingface.json"] in added
    assert ["git", "add", "--", "src/llmcapa/_masters.py"] in added


def test_run_provider_rejects_master_table_change_for_other_providers(
    tmp_path, monkeypatch
):
    result, _added = _run_provider_with_fake_updater(
        tmp_path,
        monkeypatch,
        "google",
        "google.json",
        {"src/llmcapa/data/google.json", "src/llmcapa/_masters.py"},
    )

    assert result["status"] == "failed"
    assert "unexpected files modified" in result["reason"]


def test_run_provider_reports_final_updater_error(tmp_path, monkeypatch):
    monkeypatch.setattr(refresh, "ROOT", tmp_path)
    data_dir = tmp_path / "src" / "llmcapa" / "data"
    data_dir.mkdir(parents=True)
    catalog_path = data_dir / "google.json"
    catalog_path.write_bytes(
        refresh.serialize_json(_complete_catalog()).encode("utf-8")
    )
    monkeypatch.setattr(refresh, "DATA_DIR", data_dir)
    monkeypatch.setattr(refresh, "restore_unstaged", lambda: None)

    class FailedProcess:
        def wait(self, timeout=None):
            return 1

    def start_failed_process(*_args, **kwargs):
        kwargs["stdout"].write("urllib.error.HTTPError: HTTP Error 401: Unauthorized")
        kwargs["stdout"].write(chr(10))
        return FailedProcess()

    monkeypatch.setattr(refresh.subprocess, "Popen", start_failed_process)

    result = refresh.run_provider(
        "google", timeout_seconds=1, log_directory=tmp_path / "logs"
    )

    assert result["status"] == "failed"
    assert result["reason"] == (
        "updater exited with code 1: "
        "urllib.error.HTTPError: HTTP Error 401: Unauthorized"
    )


def test_resume_accepts_only_explicitly_staged_catalog_changes():
    staged_catalog = {"src/llmcapa/data/ai21.json"}
    with pytest.raises(ValueError, match="--resume-staged-catalogs"):
        refresh.validate_staged_catalogs(staged_catalog, allow_staged_catalogs=False)

    refresh.validate_staged_catalogs(staged_catalog, allow_staged_catalogs=True)
    refresh.validate_staged_catalogs(
        {"src/llmcapa/data/catalog.sqlite3"}, allow_staged_catalogs=True
    )
    refresh.validate_staged_catalogs(
        {"scripts/refresh_catalogs.py"}, allow_staged_catalogs=True
    )
    refresh.validate_staged_catalogs(
        {
            "scripts/_update_amazon.py",
            "tests/test_amazon_catalog_updater.py",
            "scripts/_update_azure_foundry.py",
            "scripts/_update_google.py",
            "scripts/_update_vertex_ai.py",
            "scripts/_update_cloudflare_workers_ai.py",
            "tests/test_cloudflare_updater.py",
            "tests/test_azure_provider_alias.py",
            "scripts/_scrape_huggingface.py",
            "tests/test_catalog_refresh_regressions.py",
            "scripts/provider_updates/bytedance-seed.py",
            "tests/test_provider_inventory_refresh.py",
            "tests/test_provider_http.py",
            "src/llmcapa/registry.py",
            "tests/test_catalog_index.py",
            "scripts/_update_sarashina.py",
            "tests/test_sarashina.py",
            "scripts/_update_modellix.py",
            "scripts/_update_modellix_media.py",
            "tests/test_new_provider_updaters.py",
            "tests/test_liquid_provider.py",
        },
        allow_staged_catalogs=True,
    )

    with pytest.raises(ValueError, match="unrelated staged changes"):
        refresh.validate_staged_catalogs(
            {"src/llmcapa/models.py"}, allow_staged_catalogs=True
        )


def test_report_lists_all_model_changes_and_failed_provider(tmp_path):
    results = [
        {
            "provider": "google",
            "status": "updated",
            "changes": {
                "added": ["new-model"],
                "removed": ["old-model"],
                "modified": {"known-model": ["pricing.input_per_1m"]},
            },
        },
        {
            "provider": "anthropic",
            "status": "failed",
            "reason": "network unavailable",
        },
        {
            "provider": "sakura",
            "status": "unsupported",
            "reason": "no updater",
        },
    ]
    totals = refresh.write_reports(results, tmp_path)
    assert totals == {
        "updated": 1,
        "unchanged": 0,
        "failed": 1,
        "unsupported": 1,
        "added": 1,
        "modified": 1,
        "removed": 1,
    }
    markdown = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "new-model" in markdown
    assert "old-model" in markdown
    assert "pricing.input_per_1m" in markdown
    assert "network unavailable" in markdown
    assert len(json.loads((tmp_path / "report.json").read_text())["providers"]) == 3


def test_loader_rejects_invalid_json_and_root(tmp_path):
    path = tmp_path / "provider.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        refresh.load_catalog(path)
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(TypeError, match="root"):
        refresh.load_catalog(path)


def test_timeout_terminates_provider_process_group_before_restore(
    tmp_path, monkeypatch
):
    if os.name == "nt":
        pytest.skip("POSIX process-group test")

    monkeypatch.setattr(refresh, "ROOT", tmp_path)
    data_dir = tmp_path / "src" / "llmcapa" / "data"
    data_dir.mkdir(parents=True)
    (data_dir / "google.json").write_text(
        json.dumps(_catalog("model-1")), encoding="utf-8"
    )
    monkeypatch.setattr(refresh, "DATA_DIR", data_dir)
    calls = []

    class FakeProcess:
        pid = 54321

        def __init__(self):
            self.wait_count = 0

        def wait(self, timeout=None):
            self.wait_count += 1
            if self.wait_count == 1:
                raise subprocess.TimeoutExpired("update", timeout)
            calls.append("reaped")
            return 0

    fake_proc = FakeProcess()

    def fake_popen(command, **kwargs):
        assert "--provider" in command
        assert kwargs["start_new_session"] is True
        assert kwargs["stdin"] == subprocess.DEVNULL
        assert kwargs["env"]["PYTHONUNBUFFERED"] == "1"
        calls.append("spawned")
        return fake_proc

    monkeypatch.setattr(refresh.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(
        refresh.os,
        "killpg",
        lambda pid, sig: calls.append(("kill-group", pid, sig)),
    )
    monkeypatch.setattr(refresh, "restore_unstaged", lambda: calls.append("restored"))
    result = refresh.run_provider(
        "google", timeout_seconds=1, log_directory=tmp_path / "logs"
    )
    assert result["status"] == "failed"
    assert "timed out" in result["reason"]
    assert calls[0] == "spawned"
    assert calls[1][0] == "kill-group"
    assert calls[1][1] == fake_proc.pid
    assert calls[2:] == ["reaped", "restored"]


def test_huggingface_default_cutoffs_require_downloads_and_likes():
    assert hf_scraper.DEFAULT_MIN_DOWNLOADS == 500
    assert hf_scraper.DEFAULT_MIN_LIKES == 100


def test_huggingface_scraper_retries_and_stops_at_likes_cutoff(monkeypatch, capsys):
    next_url = "https://huggingface.co/api/models?cursor=next"
    requests_seen = []
    sleeps = []
    responses = [
        {"status": 429, "headers": {"Retry-After": "0"}, "models": []},
        {
            "status": 200,
            "headers": {"Link": f'<{next_url}>; rel="next"'},
            "models": [
                {"id": "popular/model-a", "downloads": 10000, "likes": 900},
                {"id": "popular/model-b", "downloads": 600, "likes": 800},
            ],
        },
        {
            "status": 200,
            "headers": {},
            "models": [
                {"id": "small/model-c", "downloads": 4500, "likes": 150},
                {"id": "small/model-d", "downloads": 400, "likes": 99},
            ],
        },
    ]

    class FakeResponse:
        def __init__(self, data):
            self.status_code = data["status"]
            self.headers = data["headers"]
            self.payload = data["models"]
            self.text = "rate limited" if self.status_code == 429 else ""

        def json(self):
            return self.payload

    class FakeSession:
        def get(self, url, **kwargs):
            requests_seen.append((url, kwargs))
            return FakeResponse(responses[len(requests_seen) - 1])

        def close(self):
            pass

    monkeypatch.setattr(hf_scraper.requests, "Session", FakeSession)
    monkeypatch.setattr(hf_scraper.time, "sleep", sleeps.append)

    models = hf_scraper.fetch_models(min_downloads=500, min_likes=100)

    assert [model["id"] for model in models] == [
        "popular/model-a",
        "popular/model-b",
        "small/model-c",
    ]
    # 429 retry, first page, threshold page.
    assert len(requests_seen) == 3
    assert requests_seen[0][1]["params"]["sort"] == "likes"
    assert requests_seen[2][0] == next_url
    assert sleeps == [1.0, 0.3]
    assert "Likes threshold reached" in capsys.readouterr().out


def test_huggingface_scraper_requires_both_downloads_and_likes(monkeypatch):
    pages = [
        [
            {"id": "org/noted-new", "downloads": 692, "likes": 150},
            {"id": "org/liked-not-downloaded", "downloads": 499, "likes": 140},
            {"id": "org/downloaded-not-liked", "downloads": 9000, "likes": 99},
        ]
    ]
    requests_seen = []

    class FakeResponse:
        def __init__(self, models):
            self.status_code = 200
            self.headers = {}
            self.text = ""
            self.payload = models

        def json(self):
            return self.payload

    class FakeSession:
        def get(self, url, **kwargs):
            requests_seen.append((url, kwargs))
            return FakeResponse(pages[len(requests_seen) - 1])

        def close(self):
            pass

    monkeypatch.setattr(hf_scraper.requests, "Session", FakeSession)
    monkeypatch.setattr(hf_scraper.time, "sleep", lambda _seconds: None)

    models = hf_scraper.fetch_models(min_downloads=500, min_likes=100)

    assert [model["id"] for model in models] == ["org/noted-new"]
    assert requests_seen[0][1]["params"]["sort"] == "likes"
    assert len(requests_seen) == 1


def test_sambanova_fetch_page_retries_transient_forbidden_response(monkeypatch, capsys):
    attempts = []
    sleeps = []

    def fake_fetch_text(*_args, **_kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            raise HTTPError(
                sambanova.SOURCE,
                403,
                "Forbidden",
                {"Retry-After": "0"},
                BytesIO(),
            )
        return "official model page"

    monkeypatch.setattr(sambanova, "fetch_text", fake_fetch_text)
    monkeypatch.setattr(sambanova.time, "sleep", sleeps.append)

    assert sambanova.fetch_page() == "official model page"
    assert len(attempts) == 2
    assert sleeps == [1.0]
    assert "Temporary SambaNova docs HTTP 403" in capsys.readouterr().out


def test_slow_provider_timeout_overrides_are_configured():
    assert refresh.PROVIDER_TIMEOUT_OVERRIDES == {
        "azure-foundry": 600,
        "huggingface": 600,
    }


def _complete_catalog() -> dict:
    return {
        "models": [
            {
                "model_id": "model-1",
                "context_window": 1024,
                "max_output_tokens": 256,
                "pricing": {
                    "input_per_1m": 5.0,
                    "output_per_1m": 25.0,
                    "currency": "USD",
                },
                "extra": {"cached_input_per_1m": 0.5},
                "image": {"generation": True, "status": "documented"},
                "audio": {"transcription": True},
                "video": {"generation": True, "status": "documented"},
                "decision": {"decision": True},
                "document": {"accepts_documents": True},
                "embedding": {"supported": True},
                "rerank": {"supported": True},
                "computer_use": {"supported": True},
                "spatial": {"supported": True},
            }
        ]
    }


def test_refresh_guard_accepts_complete_updated_metadata():
    old = _complete_catalog()
    updated = json.loads(json.dumps(old))
    updated["models"][0]["pricing"]["input_per_1m"] = 6.0
    refresh.validate_refreshed_catalog(old, updated)


@pytest.mark.parametrize("key", ["context_window", "max_output_tokens"])
def test_refresh_guard_rejects_incomplete_model_records(key):
    previous = _complete_catalog()
    updated = json.loads(json.dumps(previous))
    del updated["models"][0][key]
    with pytest.raises(ValueError, match="missing or invalid"):
        refresh.validate_refreshed_catalog(previous, updated)


@pytest.mark.parametrize(
    "key",
    [
        "image",
        "audio",
        "video",
        "decision",
        "document",
        "embedding",
        "rerank",
        "computer_use",
        "spatial",
    ],
)
def test_refresh_guard_rejects_lost_documented_capabilities(key):
    previous = _complete_catalog()
    updated = json.loads(json.dumps(previous))
    del updated["models"][0][key]
    with pytest.raises(ValueError, match=f"documented {key} was lost"):
        refresh.validate_refreshed_catalog(previous, updated)


@pytest.mark.parametrize(
    ("field", "removed"),
    [
        ("input_modalities", "image"),
        ("output_modalities", "audio"),
    ],
)
def test_refresh_guard_rejects_lost_documented_modalities(field, removed):
    previous = _complete_catalog()
    previous["models"][0][field] = ["text", removed]
    updated = json.loads(json.dumps(previous))
    updated["models"][0][field] = ["text"]
    with pytest.raises(ValueError, match=f"documented {field} was lost"):
        refresh.validate_refreshed_catalog(previous, updated)

    updated["models"][0].pop(field)
    with pytest.raises(ValueError, match=f"documented {field} was lost"):
        refresh.validate_refreshed_catalog(previous, updated)


def test_refresh_guard_allows_documented_modality_expansion():
    previous = _complete_catalog()
    previous["models"][0]["input_modalities"] = ["text"]
    updated = json.loads(json.dumps(previous))
    updated["models"][0]["input_modalities"] = ["text", "image"]
    refresh.validate_refreshed_catalog(previous, updated)


def test_authoritatively_enumerated_fields_can_remove_stale_capabilities():
    previous = _complete_catalog()
    previous["models"][0]["input_modalities"] = ["text", "image", "video"]
    previous["models"][0]["video"] = {"accepts_video_input": True}
    updated = json.loads(json.dumps(previous))
    updated["models"][0]["input_modalities"] = ["text", "image"]
    updated["models"][0].pop("video")
    updated["models"][0]["extra"]["officially_enumerated_capability_fields"] = [
        "input_modalities",
        "video",
    ]

    assert refresh.preserve_known_capabilities(previous, updated) == 0
    refresh.validate_refreshed_catalog(previous, updated)


def test_authoritative_billing_fields_can_clear_an_inferred_rate():
    previous = _complete_catalog()
    previous["models"][0]["extra"]["cache_write_per_1m"] = 1.25
    updated = json.loads(json.dumps(previous))
    updated["models"][0]["extra"].pop("cache_write_per_1m")
    updated["models"][0]["extra"]["officially_enumerated_billing_fields"] = [
        "cache_write_per_1m"
    ]

    refresh.validate_refreshed_catalog(previous, updated)


def test_refresh_guard_does_not_treat_billing_metadata_as_a_rate():
    previous = _complete_catalog()
    previous["models"][0]["extra"]["officially_enumerated_billing_fields"] = [
        "cache_write_per_1m"
    ]
    updated = json.loads(json.dumps(previous))
    updated["models"][0]["extra"].pop("officially_enumerated_billing_fields")

    refresh.validate_refreshed_catalog(previous, updated)


@pytest.mark.parametrize(
    ("container", "value", "path"),
    [
        (
            "pricing_regional",
            {"us": {"output_per_1m": 0.0}},
            ("us", "output_per_1m"),
        ),
        (
            "input_context_pricing_tiers",
            [{"input_context": "short", "cache_read_per_1m": 0.0}],
            (0, "cache_read_per_1m"),
        ),
    ],
)
def test_refresh_guard_rejects_lost_nested_prices(container, value, path):
    previous = _complete_catalog()
    previous["models"][0]["extra"][container] = value
    updated = json.loads(json.dumps(previous))
    nested = updated["models"][0]["extra"][container]
    for key in path[:-1]:
        nested = nested[key]
    del nested[path[-1]]
    with pytest.raises(ValueError, match="known .* was lost"):
        refresh.validate_refreshed_catalog(previous, updated)


def test_refresh_guard_rejects_missing_pricing_tier():
    previous = _complete_catalog()
    previous["models"][0]["extra"]["input_context_pricing_tiers"] = [
        {"input_context": "short", "input_per_1m": 0.2},
        {"input_context": "long", "input_per_1m": 0.4},
    ]
    updated = json.loads(json.dumps(previous))
    updated["models"][0]["extra"]["input_context_pricing_tiers"].pop()
    with pytest.raises(ValueError, match="known input_context_pricing_tiers was lost"):
        refresh.validate_refreshed_catalog(previous, updated)


def test_refresh_guard_rejects_replaced_context_pricing_tier():
    previous = _complete_catalog()
    previous["models"][0]["extra"]["input_context_pricing_tiers"] = [
        {"input_context": "≤ 100K", "input_per_1m": 0.1},
        {"input_context": "> 100K", "input_per_1m": 0.3},
    ]
    updated = json.loads(json.dumps(previous))
    tiers = updated["models"][0]["extra"]["input_context_pricing_tiers"]
    tiers[1] = {"input_context": "> 200K", "input_per_1m": 0.3}
    with pytest.raises(ValueError, match="tier was lost"):
        refresh.validate_refreshed_catalog(previous, updated)


def test_refresh_guard_matches_identified_tiers_when_reordered():
    previous = _complete_catalog()
    previous["models"][0]["extra"]["input_context_pricing_tiers"] = [
        {"input_context": "≤ 100K", "input_per_1m": 0.1},
        {"input_context": "> 100K", "input_per_1m": 0.3},
    ]
    updated = json.loads(json.dumps(previous))
    tiers = updated["models"][0]["extra"]["input_context_pricing_tiers"]
    tiers.reverse()
    tiers[0]["input_per_1m"] = 0.4
    refresh.validate_refreshed_catalog(previous, updated)


def test_refresh_guard_identifies_tiers_by_prompt_token_thresholds():
    previous = _complete_catalog()
    previous["models"][0]["extra"]["input_context_pricing_tiers"] = [
        {"min_prompt_tokens": 0, "max_prompt_tokens": 100_000, "input_per_1m": 0.1},
        {"min_prompt_tokens": 100_001, "input_per_1m": 0.2},
    ]
    updated = json.loads(json.dumps(previous))
    updated["models"][0]["extra"]["input_context_pricing_tiers"][1][
        "min_prompt_tokens"
    ] = 200_001
    with pytest.raises(ValueError, match="tier was lost"):
        refresh.validate_refreshed_catalog(previous, updated)


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("utc_start", "14:00"),
        ("utc_end", "21:00"),
        ("utc_days", [2, 3]),
    ],
)
def test_refresh_guard_rejects_replaced_utc_pricing_override(field, replacement):
    previous = _complete_catalog()
    previous["models"][0]["extra"]["pricing_overrides"] = [
        {
            "utc_start": "00:00",
            "utc_end": "06:00",
            "utc_days": [0, 1],
            "input_per_1m": 0.1,
        },
        {
            "utc_start": "12:00",
            "utc_end": "18:00",
            "utc_days": [4, 5],
            "input_per_1m": 0.2,
        },
    ]
    updated = json.loads(json.dumps(previous))
    overrides = updated["models"][0]["extra"]["pricing_overrides"]
    overrides[1][field] = replacement
    with pytest.raises(ValueError, match="tier was lost"):
        refresh.validate_refreshed_catalog(previous, updated)


def test_refresh_guard_matches_utc_pricing_overrides_when_reordered():
    previous = _complete_catalog()
    previous["models"][0]["extra"]["pricing_overrides"] = [
        {
            "utc_start": "00:00",
            "utc_end": "06:00",
            "utc_days": [0],
            "input_per_1m": 0.1,
        },
        {
            "utc_start": "12:00",
            "utc_end": "18:00",
            "utc_days": [4],
            "input_per_1m": 0.2,
        },
    ]
    updated = json.loads(json.dumps(previous))
    updated["models"][0]["extra"]["pricing_overrides"].reverse()
    updated["models"][0]["extra"]["pricing_overrides"][0]["input_per_1m"] = 0.3
    refresh.validate_refreshed_catalog(previous, updated)


@pytest.mark.parametrize("extra", [["bad"], "bad", [], ""])
def test_refresh_guard_rejects_invalid_extra_on_new_models(extra):
    previous = _complete_catalog()
    updated = json.loads(json.dumps(previous))
    updated["models"].append(
        {
            "model_id": "new-model",
            "context_window": 2048,
            "max_output_tokens": 256,
            "extra": extra,
        }
    )
    with pytest.raises(TypeError, match="new-model: invalid extra"):
        refresh.validate_refreshed_catalog(previous, updated)


def test_refresh_guard_accepts_valid_extra_on_new_models():
    previous = _complete_catalog()
    updated = json.loads(json.dumps(previous))
    updated["models"].append(
        {
            "model_id": "new-model",
            "context_window": 2048,
            "max_output_tokens": 256,
            "extra": {},
        }
    )
    refresh.validate_refreshed_catalog(previous, updated)


@pytest.mark.parametrize("pricing", [["bad"], "bad", [], "", 1.5])
def test_refresh_guard_rejects_invalid_pricing_on_new_models(pricing):
    previous = _complete_catalog()
    updated = json.loads(json.dumps(previous))
    updated["models"].append(
        {
            "model_id": "new-model",
            "context_window": 2048,
            "max_output_tokens": 256,
            "pricing": pricing,
        }
    )
    with pytest.raises(TypeError, match="new-model: invalid pricing"):
        refresh.validate_refreshed_catalog(previous, updated)


@pytest.mark.parametrize("pricing", [{}, None])
def test_refresh_guard_accepts_valid_pricing_on_new_models(pricing):
    previous = _complete_catalog()
    updated = json.loads(json.dumps(previous))
    updated["models"].append(
        {
            "model_id": "new-model",
            "context_window": 2048,
            "max_output_tokens": 256,
            "pricing": pricing,
        }
    )
    refresh.validate_refreshed_catalog(previous, updated)


@pytest.mark.parametrize("pricing", [["bad"], "bad", []])
def test_refresh_guard_rejects_invalid_pricing_on_existing_models(pricing):
    previous = _complete_catalog()
    updated = json.loads(json.dumps(previous))
    updated["models"][0]["pricing"] = pricing
    with pytest.raises(TypeError, match="model-1: invalid pricing"):
        refresh.validate_refreshed_catalog(previous, updated)


@pytest.mark.parametrize("extra", [["bad"], "bad", [], ""])
def test_refresh_guard_rejects_invalid_extra_types(extra):
    previous = _complete_catalog()
    updated = json.loads(json.dumps(previous))
    updated["models"][0]["extra"] = extra
    with pytest.raises(TypeError, match="invalid extra"):
        refresh.validate_refreshed_catalog(previous, updated)


def test_refresh_guard_rejects_erased_known_rates():
    previous = _complete_catalog()
    updated = json.loads(json.dumps(previous))
    updated["models"][0]["pricing"]["output_per_1m"] = None
    with pytest.raises(ValueError, match="known output_per_1m was lost"):
        refresh.validate_refreshed_catalog(previous, updated)


@pytest.mark.parametrize("container", ["pricing", "extra"])
def test_refresh_guard_rejects_missing_cached_input_rate(container):
    previous = _complete_catalog()
    previous["models"][0]["pricing"]["cached_input_per_1m"] = 0.5
    updated = json.loads(json.dumps(previous))
    del updated["models"][0][container]["cached_input_per_1m"]
    with pytest.raises(ValueError, match="known cached_input_per_1m was lost"):
        refresh.validate_refreshed_catalog(previous, updated)


@pytest.mark.parametrize(
    "key",
    [
        "tts_input_price",
        "tts_price",
        "price_per_min",
        "audio_price_per_min",
        "price_per_m_pages",
        "price_per_m_pages_annotation",
        "price_per_1m_chars",
        "price_per_hour",
        "price_per_minute",
        "price_per_image",
        "price_per_second",
        "image_cost_per_frame",
        "audio_billing_rate",
        "cache_read_per_1m",
        "cache_write_per_1m",
        "audio_input_per_1m",
        "image_output_per_1m",
    ],
)
def test_refresh_guard_rejects_missing_specialty_price_including_zero(key):
    previous = _complete_catalog()
    previous["models"][0]["extra"][key] = 0.0
    updated = json.loads(json.dumps(previous))
    del updated["models"][0]["extra"][key]
    with pytest.raises(ValueError, match=f"known {key} was lost"):
        refresh.validate_refreshed_catalog(previous, updated)


def test_refresh_guard_rejects_missing_new_pricing_units():
    previous = _complete_catalog()
    previous["models"][0]["pricing"]["price_per_second"] = 0.0
    updated = json.loads(json.dumps(previous))
    del updated["models"][0]["pricing"]["price_per_second"]
    with pytest.raises(ValueError, match="known price_per_second was lost"):
        refresh.validate_refreshed_catalog(previous, updated)


def test_refresh_guard_rejects_cached_output_rate_inversion():
    previous = _complete_catalog()
    updated = json.loads(json.dumps(previous))
    updated["models"][0]["pricing"]["output_per_1m"] = 0.5
    updated["models"][0]["extra"]["cached_input_per_1m"] = 25.0
    with pytest.raises(ValueError, match="cached and output prices swapped"):
        refresh.validate_refreshed_catalog(previous, updated)


def test_refresh_guard_rejects_deleting_cited_models():
    previous = _complete_catalog()
    previous["models"][0]["extra"]["context_window_source"] = "https://example.org"
    updated = _complete_catalog()
    updated["models"][0]["model_id"] = "replacement-model"
    with pytest.raises(ValueError, match="model disappeared from provider catalog"):
        refresh.validate_refreshed_catalog(previous, updated)


def test_refresh_guard_rejects_omitted_plain_text_model():
    previous = {
        "models": [
            {
                "model_id": "plain-text",
                "context_window": 163840,
                "max_output_tokens": 4096,
                "pricing": {"input_per_1m": 0.2, "output_per_1m": 0.4},
            },
            {"model_id": "other", "context_window": 512, "max_output_tokens": 128},
        ]
    }
    updated = {"models": [previous["models"][1]]}
    with pytest.raises(ValueError, match="plain-text: model disappeared"):
        refresh.validate_refreshed_catalog(previous, updated)


def test_xai_refresh_without_scratch_snapshot(tmp_path, monkeypatch):
    """A clean checkout must fetch xAI models before any scratch file exists."""
    import _scrape_xai
    import _update_xai

    snapshot = tmp_path / "_scratch_xai_listmodels_parsed.json"
    monkeypatch.setattr(_update_xai, "LISTMODELS", snapshot)
    monkeypatch.setattr(_scrape_xai, "fetch", lambda: "official model table")

    def fake_parse(markdown):
        assert markdown == "official model table"
        return [{"name": "grok-test", "promptTextTokenPrice": 1.0}]

    monkeypatch.setattr(_scrape_xai, "parse", fake_parse)
    models = _update_xai.load_listmodels()
    assert models == [{"name": "grok-test", "promptTextTokenPrice": 1.0}]
    assert json.loads(snapshot.read_text(encoding="utf-8")) == models
    assert _update_xai.LISTMODELS_FALLBACK is False


def test_hf_pipeline_change_replaces_old_modalities_in_refresh_guard():
    previous = _complete_catalog()
    old_row = previous["models"][0]
    old_row.update(
        {
            "provider": "huggingface",
            "pipeline_tag": "image-to-image",
            "input_modalities": ["image"],
            "output_modalities": ["image"],
            "supports_vision": True,
        }
    )
    updated = json.loads(json.dumps(previous))
    new_row = updated["models"][0]
    new_row.update(
        {
            "pipeline_tag": "text-to-image",
            "input_modalities": ["text"],
            "output_modalities": ["image"],
            "supports_vision": False,
        }
    )

    assert refresh.preserve_known_capabilities(previous, updated) == 0
    refresh.validate_refreshed_catalog(previous, updated)
    assert new_row["input_modalities"] == ["text"]


def test_hf_legacy_output_placeholder_migrates_to_unknown():
    previous = _complete_catalog()
    old_row = previous["models"][0]
    old_row["provider"] = "huggingface"
    old_row["max_output_tokens"] = refresh.HF_LEGACY_MAX_OUTPUT_DEFAULT
    updated = json.loads(json.dumps(previous))
    updated["models"][0]["max_output_tokens"] = 0

    assert refresh.preserve_known_capabilities(previous, updated) == 0
    refresh.validate_refreshed_catalog(previous, updated)


@pytest.mark.parametrize("actions", [False, True])
def test_refresh_syncs_sqlite_once_after_provider_updates(
    monkeypatch, tmp_path, actions
):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    if actions:
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr(refresh, "ROOT", tmp_path)
    monkeypatch.setattr(refresh, "DATA_DIR", tmp_path)
    monkeypatch.setattr(refresh, "PROVIDER_SCRIPTS", {"a": "a.py", "b": "b.py"})
    events = []

    def run(command, **kwargs):
        if command[1] == "add":
            events.append("stage-db")
            assert command[-1] == "src/llmcapa/data/catalog.sqlite3"
        return subprocess.CompletedProcess(command, 0, stdout=b"")

    def update(provider, **kwargs):
        events.append(provider)
        return {"provider": provider, "status": "updated"}

    def sync(root):
        assert root == tmp_path
        events.append("sync-db")
        return 0

    monkeypatch.setattr(refresh.subprocess, "run", run)
    monkeypatch.setattr(refresh, "run_provider", update)
    monkeypatch.setattr(refresh, "sync_catalog_db", sync)
    refresh.refresh("all", 10, tmp_path / "report")
    expected = ["a", "b"] if actions else ["a", "b", "sync-db", "stage-db"]
    assert events == expected


_MISSING = object()


def _row_with_video(video: object) -> dict:
    row = {
        "model_id": "gemma-4-31B-it",
        "context_window": 100,
        "max_output_tokens": 10,
    }
    if video is not _MISSING:
        row["video"] = video
    return {"models": [row]}


def test_refresh_preserves_zero_indexed_profile_reference():
    previous = _row_with_video(0)
    updated = _row_with_video(_MISSING)

    assert refresh.preserve_known_capabilities(previous, updated) == 1
    assert updated["models"][0]["video"] == 0
    refresh.validate_refreshed_catalog(previous, updated)


def test_refresh_validation_rejects_loss_of_zero_indexed_profile():
    previous = _row_with_video(0)
    updated = _row_with_video(_MISSING)

    with pytest.raises(ValueError, match="documented video was lost"):
        refresh.validate_refreshed_catalog(previous, updated)


def test_refresh_keeps_refreshed_zero_indexed_profile():
    previous = _row_with_video({"accepts_video_input": True})
    updated = _row_with_video(0)

    assert refresh.preserve_known_capabilities(previous, updated) == 0
    assert updated["models"][0]["video"] == 0
    refresh.validate_refreshed_catalog(previous, updated)


def test_drop_deprecated_models_removes_only_deprecated_rows():
    catalog = {
        "models": [
            {"model_id": "kept-current"},
            {"model_id": "kept-unmarked", "deprecated": False},
            {"model_id": "dropped", "deprecated": True},
        ]
    }
    assert refresh.drop_deprecated_models(catalog) == ["dropped"]
    assert [row["model_id"] for row in catalog["models"]] == [
        "kept-current",
        "kept-unmarked",
    ]
    assert refresh.drop_deprecated_models(catalog) == []


def test_drop_deprecated_models_handles_catalog_without_models():
    assert refresh.drop_deprecated_models({"provider": "overlay"}) == []


def test_retired_models_round_trip(tmp_path):
    path = tmp_path / "retired_models.json"
    refresh.save_retired_models({"openai": ["gpt-4o", "gpt-4", "gpt-4o"]}, path)
    assert refresh.load_retired_models(path) == {"openai": ["gpt-4", "gpt-4o"]}
    assert refresh.load_retired_models(tmp_path / "missing.json") == {}


def _valid_row(model_id, **overrides):
    row = {"model_id": model_id, "context_window": 100, "max_output_tokens": 10}
    row.update(overrides)
    return row


def test_validate_allows_removal_when_refresh_marks_model_deprecated():
    # A model that was active in the previous catalog and is marked
    # deprecated by this refresh is dropped before validation; the
    # disappearance must be allowed from the refresh's own evidence.
    previous = {"models": [_valid_row("newly-retired"), _valid_row("stays")]}
    refreshed = {
        "models": [
            _valid_row("newly-retired", deprecated=True),
            _valid_row("stays"),
        ]
    }
    dropped = refresh.drop_deprecated_models(refreshed)
    assert dropped == ["newly-retired"]
    refresh.validate_refreshed_catalog(previous, refreshed, set(dropped))


def test_validate_allows_newly_deprecated_removal_with_mixed_case_id():
    # model_index lowercases ids while the drop returns original case.
    previous = {"models": [_valid_row("Phi-4"), _valid_row("stays")]}
    refreshed = {"models": [_valid_row("Phi-4", deprecated=True), _valid_row("stays")]}
    dropped = refresh.drop_deprecated_models(refreshed)
    assert dropped == ["Phi-4"]
    refresh.validate_refreshed_catalog(previous, refreshed, set(dropped))


def test_validate_rejects_newly_deprecated_removal_without_evidence():
    previous = {"models": [_valid_row("newly-retired"), _valid_row("stays")]}
    refreshed = {"models": [_valid_row("stays")]}
    with pytest.raises(ValueError, match="model disappeared"):
        refresh.validate_refreshed_catalog(previous, refreshed)


def test_drop_retired_gateway_models_vercel_uses_native_model_id():
    catalog = {
        "models": [
            {
                "model_id": "claude-sonnet-4-5",
                "extra": {"native_model_id": "claude-sonnet-4-5"},
            },
            {"model_id": "gpt-5.2", "extra": {"native_model_id": "gpt-5.2"}},
            {"model_id": "no-native"},
        ]
    }
    retired = {"anthropic": ["claude-sonnet-4-5"]}
    assert refresh.drop_retired_gateway_models(catalog, "vercel", retired) == [
        "claude-sonnet-4-5"
    ]
    assert [row["model_id"] for row in catalog["models"]] == ["gpt-5.2", "no-native"]


def test_drop_retired_gateway_models_openrouter_uses_maker_prefix():
    catalog = {
        "models": [
            {"model_id": "openai/gpt-4o"},
            {"model_id": "openai/gpt-5.2"},
            {"model_id": "anthropic/claude-sonnet-4-5"},
        ]
    }
    retired = {"openai": ["gpt-4o"]}
    assert refresh.drop_retired_gateway_models(catalog, "openrouter", retired) == [
        "openai/gpt-4o"
    ]
    assert [row["model_id"] for row in catalog["models"]] == [
        "openai/gpt-5.2",
        "anthropic/claude-sonnet-4-5",
    ]


def test_drop_retired_gateway_models_resolves_maker_aliases():
    catalog = {
        "models": [
            {"model_id": "mistralai/mistral-large-2512"},
            {"model_id": "x-ai/grok-4"},
            {"model_id": "mistralai/mistral-medium-3-6"},
        ]
    }
    retired = {"mistral": ["mistral-large-2512"], "xai": ["grok-4"]}
    assert refresh.drop_retired_gateway_models(catalog, "openrouter", retired) == [
        "mistralai/mistral-large-2512",
        "x-ai/grok-4",
    ]
    assert [row["model_id"] for row in catalog["models"]] == [
        "mistralai/mistral-medium-3-6"
    ]


def test_drop_retired_gateway_models_resolves_variant_canonical_slug():
    catalog = {
        "models": [
            {
                "model_id": "mistralai/codestral-2508:batch",
                "extra": {"canonical_slug": "mistralai/codestral-2508"},
            },
            {
                "model_id": "openai/gpt-5-mini:batch",
                "extra": {"canonical_slug": "openai/gpt-5-mini-2025-08-07"},
            },
            {
                "model_id": "openai/gpt-4o:batch",
                "extra": {"canonical_slug": "openai/gpt-4o"},
            },
        ]
    }
    retired = {"mistral": ["codestral-2508"], "openai": ["gpt-4o", "gpt-5-mini"]}
    assert refresh.drop_retired_gateway_models(catalog, "openrouter", retired) == [
        "mistralai/codestral-2508:batch",
        "openai/gpt-4o:batch",
    ]
    assert [row["model_id"] for row in catalog["models"]] == ["openai/gpt-5-mini:batch"]


def test_drop_retired_gateway_models_amazon_uses_anthropic_counterpart():
    catalog = {
        "models": [
            {"model_id": "anthropic.claude-sonnet-4-20250514-v1:0"},
            {"model_id": "anthropic.claude-sonnet-4-6"},
            {"model_id": "amazon.nova-2-lite-v1"},
        ]
    }
    retired = {"anthropic": ["claude-sonnet-4"]}
    assert refresh.drop_retired_gateway_models(catalog, "amazon", retired) == [
        "anthropic.claude-sonnet-4-20250514-v1:0"
    ]
    assert [row["model_id"] for row in catalog["models"]] == [
        "anthropic.claude-sonnet-4-6",
        "amazon.nova-2-lite-v1",
    ]


def test_run_provider_stages_catalog_changed_only_by_retirement_sweep(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(refresh, "ROOT", tmp_path)
    data_dir = tmp_path / "src" / "llmcapa" / "data"
    data_dir.mkdir(parents=True)
    catalog_path = data_dir / "vercel.json"
    previous = {
        "models": [
            {
                "model_id": "claude-sonnet-4-5",
                "context_window": 200000,
                "max_output_tokens": 64000,
                "extra": {"native_model_id": "claude-sonnet-4-5"},
            },
            {
                "model_id": "gpt-5.2",
                "context_window": 400000,
                "max_output_tokens": 128000,
                "extra": {"native_model_id": "gpt-5.2"},
            },
        ]
    }
    catalog_path.write_bytes(refresh.serialize_json(previous).encode("utf-8"))
    retired_path = tmp_path / "retired_models.json"
    retired_path.write_text(
        json.dumps({"anthropic": ["claude-sonnet-4-5"]}), encoding="utf-8"
    )
    monkeypatch.setattr(refresh, "RETIRED_MODELS_PATH", retired_path)

    class FakeProcess:
        def wait(self, timeout=None):
            # The updater leaves the catalog byte-identical.
            catalog_path.write_text(
                json.dumps(previous, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            return 0

    monkeypatch.setattr(refresh, "DATA_DIR", data_dir)
    monkeypatch.setattr(
        refresh.subprocess, "Popen", lambda *_args, **_kwargs: FakeProcess()
    )
    monkeypatch.setattr(refresh, "unstaged_files", lambda: set())
    monkeypatch.setattr(refresh, "restore_unstaged", lambda: None)
    added = []
    monkeypatch.setattr(
        refresh.subprocess, "run", lambda args, **_kwargs: added.append(args)
    )

    result = refresh.run_provider(
        "vercel", timeout_seconds=1, log_directory=tmp_path / "logs"
    )

    assert result["status"] == "updated"
    assert ["git", "add", "--", "src/llmcapa/data/vercel.json"] in added
    remaining = json.loads(catalog_path.read_text(encoding="utf-8"))
    assert [row["model_id"] for row in remaining["models"]] == ["gpt-5.2"]


def test_drop_retired_gateway_models_vercel_id_fallback_without_native_id():
    catalog = {
        "models": [
            {"model_id": "openai/gpt-4o", "extra": {}},
            {"model_id": "openai/gpt-5.2", "extra": {}},
            {"model_id": "some-bare-listing", "extra": {}},
        ]
    }
    dropped = refresh.drop_retired_gateway_models(
        catalog, "vercel", {"openai": ["gpt-4o"]}
    )
    assert dropped == ["openai/gpt-4o"]
    assert [row["model_id"] for row in catalog["models"]] == [
        "openai/gpt-5.2",
        "some-bare-listing",
    ]


def test_provider_refresh_order_runs_gateways_after_makers():
    order = refresh.provider_refresh_order(
        ["vercel", "openai", "amazon", "anthropic", "openrouter", "xai", "novita"]
    )
    assert order == [
        "anthropic",
        "openai",
        "xai",
        "amazon",
        "novita",
        "openrouter",
        "vercel",
    ]


def test_drop_retired_gateway_models_ignores_other_providers():
    catalog = {"models": [{"model_id": "gpt-4o"}]}
    retired = {"openai": ["gpt-4o"]}
    assert refresh.drop_retired_gateway_models(catalog, "openai", retired) == []
    assert len(catalog["models"]) == 1


def test_refresh_guard_allows_deprecated_model_removal():
    previous = _complete_catalog()
    retired = json.loads(json.dumps(previous["models"][0]))
    retired["model_id"] = "model-retired"
    retired["deprecated"] = True
    previous["models"].append(retired)
    updated = json.loads(json.dumps(previous))
    updated["models"] = [
        row for row in updated["models"] if row["model_id"] != "model-retired"
    ]
    refresh.validate_refreshed_catalog(previous, updated)


def test_refresh_guard_still_rejects_current_model_removal():
    previous = _complete_catalog()
    updated = json.loads(json.dumps(previous))
    updated["models"][0]["model_id"] = "model-2"
    with pytest.raises(ValueError, match="disappeared"):
        refresh.validate_refreshed_catalog(previous, updated)
