"""SQLite generation must preserve bundled registry contents and precedence."""

import json
import sqlite3
import zlib
from contextlib import closing

import pytest

from llmcapa import Capability, _catalog_db
from llmcapa import registry as registry_module
from llmcapa._catalog_db import build_catalog, check_catalog
from llmcapa._catalog_index import CAPABILITY_COLUMNS, CatalogIndex, candidate_ids


def test_catalog_database_preserves_lookup_indexes(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    native = {
        "provider": "openai",
        "model_id": "example",
        "aliases": ["shared", "native"],
        "context_window": 1000,
        "max_output_tokens": 100,
    }
    aggregator = {
        **native,
        "provider": "openrouter",
        "aliases": ["shared", "router"],
        "context_window": 2000,
    }
    for filename, records in (
        ("openai.json", [native, {**native, "model_id": "second", "aliases": []}]),
        ("openrouter.json", [aggregator]),
    ):
        (data / filename).write_text(json.dumps({"models": records}), encoding="utf-8")
    monkeypatch.setattr(registry_module.resources, "files", lambda _: data)

    def unexpected_cache(_self):
        pytest.fail("build must not read local user caches")

    monkeypatch.setattr(
        registry_module.Registry, "_load_openrouter_cache", unexpected_cache
    )
    monkeypatch.setattr(_catalog_db, "_BLOCK_SIZE", 2)
    registry = registry_module.Registry()
    registry._load_bundled_files()
    destination = tmp_path / "catalog.sqlite3"
    build_catalog(destination)
    check_catalog(destination)

    with closing(sqlite3.connect(destination)) as database:
        assert database.execute("PRAGMA user_version").fetchone() == (5,)
        assert database.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert database.execute("PRAGMA foreign_key_check").fetchall() == []
        blocks = {
            key: json.loads(zlib.decompress(payload))
            for key, payload in database.execute(
                "SELECT id, payload FROM capability_blocks"
            )
        }
        assert [len(records) for records in blocks.values()] == [2, 1]
        index = CatalogIndex(destination)
        index._modality_lists = {
            row_id: tuple(json.loads(value))
            for row_id, value in database.execute(
                "SELECT id, value FROM modality_lists"
            )
        }
        column_sql = ", ".join(f"capabilities.{name}" for name in CAPABILITY_COLUMNS)
        for provider, models in registry._by_provider.items():
            rows = database.execute(
                f"""
                SELECT model_key, block_id, position, {column_sql} FROM models
                JOIN capabilities ON capabilities.id = models.capability_id
                WHERE provider = ? ORDER BY ordinal
                """,
                (provider,),
            )
            assert {
                key: Capability.from_dict(
                    index._merge_columns(database, blocks[block_id][position], cols)
                )
                for key, block_id, position, *cols in rows
            } == models
        rows = database.execute(f"""
            SELECT model_key, block_id, position, {column_sql} FROM flat_models
            JOIN capabilities ON capabilities.id = flat_models.capability_id
            ORDER BY ordinal
            """)
        assert {
            key: Capability.from_dict(
                index._merge_columns(database, blocks[block_id][position], cols)
            )
            for key, block_id, position, *cols in rows
        } == registry._models
        assert dict(database.execute("SELECT * FROM aliases")) == registry._alias_index
        assert len(candidate_ids(database, "alias", "shared")) == 2
        assert database.execute(
            "SELECT COUNT(*) FROM strings WHERE value = ?", ("example",)
        ).fetchone() == (1,)
        assert database.execute(
            "SELECT COUNT(*) FROM model_entries WHERE model_key_id = "
            "(SELECT id FROM strings WHERE value = ?)",
            ("example",),
        ).fetchone() == (2,)
        assert (
            database.execute(
                "SELECT name FROM sqlite_master WHERE name = 'scoped_aliases'"
            ).fetchone()
            is None
        )
        assert set(database.execute("SELECT * FROM provider_files")) == {
            (provider, filename)
            for provider, filenames in registry._catalog_files_by_provider.items()
            for filename in filenames
        }

    source = data / "openai.json"
    source.write_bytes(source.read_bytes() + b"\n")
    with pytest.raises(RuntimeError, match="Stale SQLite catalog"):
        check_catalog(destination)


def test_missing_catalog_is_not_generated_by_check(tmp_path):
    destination = tmp_path / "missing.sqlite3"
    with pytest.raises(RuntimeError, match="Missing SQLite catalog"):
        check_catalog(destination)
    assert not destination.exists()


def test_failed_build_keeps_existing_database(tmp_path, monkeypatch):
    destination = tmp_path / "catalog.sqlite3"
    destination.write_bytes(b"previous snapshot")

    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setattr(registry_module.resources, "files", lambda _: data)

    def broken(_self):
        raise ValueError("invalid catalog")

    monkeypatch.setattr(registry_module.Registry, "_load_bundled_files", broken)
    with pytest.raises(ValueError, match="invalid catalog"):
        build_catalog(destination)
    assert destination.read_bytes() == b"previous snapshot"


def test_compact_lookup_blocks_preserve_candidates(monkeypatch):
    from llmcapa import _catalog_index

    monkeypatch.setattr(_catalog_index, "_LOOKUP_BLOCK_SIZE", 2)
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.executescript(_catalog_index.LOOKUP_SCHEMA)
        builder = _catalog_index.LookupBuilder(conn)
        for record_id, cap in enumerate(
            (
                Capability(
                    provider="openai",
                    model_id="model-long-1.1",
                    display_name="模型Ａ",
                    aliases=[" shared ", "family-2.1"],
                ),
                Capability(
                    provider="openai",
                    model_id="model-long-1.2",
                    aliases=["shared"],
                ),
                Capability(provider="openai", model_id="model-long-1.3"),
            ),
            start=1,
        ):
            builder.add(record_id, cap)
        builder.finish()
        assert candidate_ids(conn, "alias", "shared") == {1, 2}
        assert candidate_ids(conn, "prefix", "m") == {1, 2, 3}
        assert candidate_ids(conn, "prefix", "model-long-1.2") == {2}
        assert candidate_ids(conn, "prefix", "模型") == {1}
        assert candidate_ids(conn, "numeric", "model-long-<version>") == {1, 2, 3}
        assert candidate_ids(conn, "numeric", "family-<version>") == {1}
        assert candidate_ids(conn, "prefix", "model-long-9") == set()


def test_stored_record_drops_master_tool_search_profile():
    from llmcapa._masters import tool_search_profile

    cap = Capability(
        provider="openai",
        model_id="example",
        supports_tool_search=True,
        tool_search=tool_search_profile("openai"),
    )
    record = _catalog_db._stored_record(cap)
    assert "tool_search" not in record
    assert record["supports_tool_search"] is True


def test_stored_record_keeps_explicit_tool_search_profile():
    from llmcapa.models import ToolSearchCapability

    explicit = ToolSearchCapability.from_dict({"execution": ["client"]})
    cap = Capability(
        provider="openai",
        model_id="example",
        supports_tool_search=True,
        tool_search=explicit,
    )
    record = _catalog_db._stored_record(cap)
    assert record["tool_search"] == explicit.to_dict()


def test_stored_record_converts_master_endpoints_to_refs():
    from llmcapa._masters import ENDPOINTS, endpoint_ref

    custom = {"base_url": "https://example.invalid/v1"}
    cap = Capability(
        provider="openai",
        model_id="example",
        extra={"endpoints": [dict(ENDPOINTS[0]), custom]},
    )
    record = _catalog_db._stored_record(cap)
    assert record["extra"]["endpoints"] == [endpoint_ref(ENDPOINTS[0]), custom]


def test_stored_record_converts_master_profiles_to_refs():
    from llmcapa._masters import DOCUMENT_PROFILES, profile_ref
    from llmcapa.models import DocumentCapability

    cap = Capability(
        provider="openai",
        model_id="example",
        document=DocumentCapability.from_dict(dict(DOCUMENT_PROFILES[0])),
    )
    record = _catalog_db._stored_record(cap)
    assert record["document"] == profile_ref("document", DOCUMENT_PROFILES[0])

    custom = Capability(
        provider="openai",
        model_id="example",
        document=DocumentCapability.from_dict(
            {**DOCUMENT_PROFILES[0], "source_url": "https://example.invalid/doc"}
        ),
    )
    record = _catalog_db._stored_record(custom)
    assert isinstance(record["document"], dict)


def test_stored_record_converts_huggingface_tags_to_refs():
    from llmcapa._masters import huggingface_tag_ref

    cap = Capability(
        provider="huggingface",
        model_id="example",
        extra={"huggingface_tags": ["license:apache-2.0", "unregistered-tag"]},
    )
    record = _catalog_db._stored_record(cap)
    assert record["extra"]["huggingface_tags"] == [
        huggingface_tag_ref("license:apache-2.0"),
        "unregistered-tag",
    ]


def test_stored_record_converts_extra_string_refs():
    from llmcapa._masters import extra_string_ref

    source = "https://docs.ollama.com/capabilities/structured-outputs"
    cap = Capability(
        provider="ollama",
        model_id="example",
        extra={"structured_output_source": source, "other": "keep-me"},
    )
    record = _catalog_db._stored_record(cap)
    assert record["extra"]["structured_output_source"] == extra_string_ref(
        "structured_output_source", source
    )
    assert record["extra"]["other"] == "keep-me"
