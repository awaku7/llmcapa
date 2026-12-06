"""Build the bundled SQLite lookup index from the authoritative JSON files."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
import zlib
from contextlib import closing
from importlib import resources
from pathlib import Path

from ._catalog_index import (
    CAPABILITY_COLUMNS,
    LOOKUP_SCHEMA,
    SUPPORTS_FIELDS,
    LookupBuilder,
    _decode_lookup_block,
)
from ._masters import (
    EXTRA_STRING_FIELDS,
    PROFILE_FIELDS,
    endpoint_ref,
    extra_string_ref,
    huggingface_tag_ref,
    serialized_profile_ref,
    tool_search_profile,
)
from .models import Capability
from .registry import Registry

_BLOCK_SIZE = 256

_COLUMN_TYPES = {
    "knowledge_cutoff": "TEXT",
    "price_input_per_1m": "REAL",
    "price_output_per_1m": "REAL",
}


def _column_ddl(name: str) -> str:
    if name.endswith("_id"):
        target = "modality_lists" if "modalities" in name else "strings"
        return f"{name} INTEGER REFERENCES {target}(id)"
    return f"{name} {_COLUMN_TYPES.get(name, 'INTEGER')}"


_CAPABILITY_COLUMNS_DDL = ",\n    ".join(
    _column_ddl(name) for name in CAPABILITY_COLUMNS
)

_SCHEMA = f"""
PRAGMA user_version = 5;
CREATE TABLE catalog_sources (
    filename TEXT PRIMARY KEY,
    sha256 TEXT NOT NULL
) WITHOUT ROWID;
CREATE TABLE strings (
    id INTEGER PRIMARY KEY,
    value TEXT NOT NULL UNIQUE
);
CREATE TABLE modality_lists (
    id INTEGER PRIMARY KEY,
    value TEXT NOT NULL UNIQUE
);
CREATE TABLE capability_blocks (
    id INTEGER PRIMARY KEY,
    payload BLOB NOT NULL,
    record_count INTEGER NOT NULL
);
CREATE TABLE capabilities (
    id INTEGER PRIMARY KEY,
    block_id INTEGER NOT NULL REFERENCES capability_blocks(id)
        DEFERRABLE INITIALLY DEFERRED,
    position INTEGER NOT NULL,
    {_CAPABILITY_COLUMNS_DDL}
);
CREATE TABLE record_regions (
    capability_id INTEGER PRIMARY KEY REFERENCES capabilities(id),
    regions TEXT NOT NULL
);
CREATE TABLE providers (
    id INTEGER PRIMARY KEY,
    provider TEXT NOT NULL UNIQUE,
    ordinal INTEGER NOT NULL
);
CREATE TABLE model_entries (
    provider_id INTEGER NOT NULL REFERENCES providers(id),
    model_key_id INTEGER NOT NULL REFERENCES strings(id),
    capability_id INTEGER NOT NULL REFERENCES capabilities(id),
    ordinal INTEGER NOT NULL,
    PRIMARY KEY (provider_id, model_key_id)
) WITHOUT ROWID;
CREATE TABLE flat_entries (
    model_key_id INTEGER PRIMARY KEY REFERENCES strings(id),
    capability_id INTEGER NOT NULL REFERENCES capabilities(id),
    ordinal INTEGER NOT NULL
);
CREATE TABLE alias_entries (
    alias_id INTEGER PRIMARY KEY REFERENCES strings(id),
    model_key_id INTEGER NOT NULL REFERENCES flat_entries(model_key_id)
);
-- Keep the reader's logical schema stable across database versions.
CREATE VIEW models AS
    SELECT p.provider, s.value AS model_key, m.capability_id, m.ordinal
    FROM model_entries AS m
    JOIN providers AS p ON p.id = m.provider_id
    JOIN strings AS s ON s.id = m.model_key_id;
CREATE VIEW flat_models AS
    SELECT s.value AS model_key, f.capability_id, f.ordinal
    FROM flat_entries AS f
    JOIN strings AS s ON s.id = f.model_key_id;
CREATE VIEW aliases AS
    SELECT a.value AS alias, s.value AS model_key
    FROM alias_entries AS e
    JOIN strings AS a ON a.id = e.alias_id
    JOIN strings AS s ON s.id = e.model_key_id;
CREATE TABLE provider_files (
    provider TEXT NOT NULL,
    filename TEXT NOT NULL,
    PRIMARY KEY (provider, filename)
) WITHOUT ROWID;
"""


def _catalog_sources() -> dict[str, str]:
    """Fingerprint source files independently of Git's Windows newline conversion."""
    return {
        entry.name: hashlib.sha256(
            entry.read_bytes().replace(b"\r\n", b"\n")
        ).hexdigest()
        for entry in sorted(
            resources.files("llmcapa.data").iterdir(), key=lambda e: e.name
        )
        if entry.name.endswith((".json", ".meta")) and entry.is_file()
    }


def check_catalog(database: Path) -> None:
    """Validate the committed database without generating or changing it."""
    database = Path(database).resolve()
    if not database.is_file():
        raise RuntimeError("Missing SQLite catalog; run scripts/build_catalog_db.py")
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as conn:
        if conn.execute("PRAGMA user_version").fetchone() != (5,):
            raise RuntimeError(
                "Unsupported SQLite catalog schema; run scripts/build_catalog_db.py"
            )
        conn.execute("SELECT kind, bucket, ordinal, payload FROM lookup_blocks LIMIT 0")
        if dict(conn.execute("SELECT * FROM catalog_sources")) != _catalog_sources():
            raise RuntimeError("Stale SQLite catalog; run scripts/build_catalog_db.py")
        if conn.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise RuntimeError("Invalid SQLite catalog")
        if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise RuntimeError("Invalid SQLite catalog references")
        max_id = conn.execute(
            "SELECT COALESCE(MAX(id), 0) FROM capabilities"
        ).fetchone()[0]
        for (payload,) in conn.execute("SELECT payload FROM lookup_blocks"):
            for _, record_id, _ in _decode_lookup_block(payload):
                if not 1 <= record_id <= max_id:
                    raise RuntimeError("Invalid SQLite lookup record reference")
        if conn.execute("""
            SELECT 1 FROM capabilities AS c
            JOIN capability_blocks AS b ON b.id = c.block_id
            WHERE c.position < 0 OR c.position >= b.record_count
            LIMIT 1
            """).fetchone():
            raise RuntimeError("Invalid SQLite catalog block positions")


def _stored_record(capability: Capability) -> dict:
    """Serialize a capability for storage in the SQLite catalog.

    A tool search profile that matches the provider master is derived
    data: it is dropped from the stored record so that editing the
    master reaches SQLite readers too (they re-attach it on load).
    An explicit profile that differs from the master is kept.
    Endpoint descriptors registered in the master are stored as master
    indexes for the same reason; unregistered descriptors stay expanded.
    Capability sub-objects (image, audio, video, document, embedding,
    rerank) that match a master profile are stored as profile indexes;
    sub-objects that differ from every profile stay expanded.
    Hugging Face tags registered in the master dictionary are stored
    as tag indexes; unregistered tags stay as strings.
    Shared extra strings (structured output source / scope) registered
    in the master are stored as indexes; unregistered strings stay.
    """
    record = capability.to_dict()
    profile = tool_search_profile(capability.provider)
    if profile is not None and record.get("tool_search") == profile.to_dict():
        del record["tool_search"]
    extra = record.get("extra")
    if isinstance(extra, dict) and isinstance(extra.get("endpoints"), list):
        converted = []
        for entry in extra["endpoints"]:
            ref = endpoint_ref(entry) if isinstance(entry, dict) else None
            converted.append(ref if ref is not None else entry)
        if converted != extra["endpoints"]:
            record["extra"] = {**extra, "endpoints": converted}
    if isinstance(extra, dict) and isinstance(extra.get("huggingface_tags"), list):
        converted = []
        for tag in extra["huggingface_tags"]:
            ref = huggingface_tag_ref(tag) if isinstance(tag, str) else None
            converted.append(ref if ref is not None else tag)
        if converted != extra["huggingface_tags"]:
            record["extra"] = {**record["extra"], "huggingface_tags": converted}
    if isinstance(extra, dict):
        for key in EXTRA_STRING_FIELDS:
            value = record["extra"].get(key)
            if isinstance(value, str):
                ref = extra_string_ref(key, value)
                if ref is not None:
                    record["extra"] = {**record["extra"], key: ref}
    for field in PROFILE_FIELDS:
        value = record.get(field)
        if isinstance(value, dict):
            ref = serialized_profile_ref(field, value)
            if ref is not None:
                record[field] = ref
    return record


def _split_record(record, string_id, modality_id):
    """Split a stored record into schema-5 column values and the remainder.

    Universal fields with the expected type move to columns on the
    capabilities table; everything else stays in the JSON block record.
    A value whose type is unexpected stays in the remainder as well, so
    merging the columns back (see CatalogIndex) always reproduces the
    original record exactly. ``string_id`` and ``modality_id`` intern
    shared values into their master tables.
    """
    remainder = dict(record)
    columns: dict[str, object] = {}
    value = remainder.get("knowledge_cutoff")
    if isinstance(value, str):
        columns["knowledge_cutoff"] = value
        del remainder["knowledge_cutoff"]
    for name in ("context_window", "max_output_tokens"):
        value = remainder.get(name)
        if isinstance(value, int) and not isinstance(value, bool):
            columns[name] = value
            del remainder[name]
    value = remainder.get("deprecated")
    if isinstance(value, bool):
        columns["deprecated"] = int(value)
        del remainder["deprecated"]
    for name in SUPPORTS_FIELDS:
        if name not in remainder:
            continue
        value = remainder.pop(name)
        if value is True:
            columns[name] = 1
        elif value is False:
            columns[name] = 0
        elif value is not None:
            remainder[name] = value
    for name, column in (
        ("display_name", "display_name_id"),
        ("license_type", "license_type_id"),
        ("tokenizer_name", "tokenizer_name_id"),
    ):
        value = remainder.get(name)
        if isinstance(value, str):
            columns[column] = string_id(value)
            del remainder[name]
    for name, column in (
        ("input_modalities", "input_modalities_id"),
        ("output_modalities", "output_modalities_id"),
    ):
        value = remainder.get(name)
        if isinstance(value, (list, tuple)):
            columns[column] = modality_id(tuple(value))
            del remainder[name]
    pricing = remainder.get("pricing")
    if isinstance(pricing, dict):
        currency = pricing.get("currency")
        core = {
            key: pricing[key]
            for key in ("input_per_1m", "output_per_1m")
            if key in pricing
        }
        if isinstance(currency, str) and all(
            isinstance(value, (int, float)) and not isinstance(value, bool)
            for value in core.values()
        ):
            columns["price_currency_id"] = string_id(currency)
            # Only float prices move to the REAL columns: a REAL column
            # reads an int price back as a float (0 becomes 0.0), so an
            # int price would not round-trip exactly. Int prices stay in
            # the remainder; the reader starts from the remainder pricing
            # and overlays the column values, so both halves recombine
            # into the original pricing.
            if isinstance(core.get("input_per_1m"), float):
                columns["price_input_per_1m"] = core["input_per_1m"]
            if isinstance(core.get("output_per_1m"), float):
                columns["price_output_per_1m"] = core["output_per_1m"]
            rest = {
                key: value
                for key, value in pricing.items()
                if key != "currency" and not (key in core and isinstance(value, float))
            }
            if rest:
                remainder["pricing"] = rest
            else:
                del remainder["pricing"]
    return tuple(columns.get(name) for name in CAPABILITY_COLUMNS), remainder


def build_catalog(destination: Path) -> None:
    """Build a clean snapshot, preserving the registry's lookup precedence."""
    sources = _catalog_sources()
    registry = Registry()
    registry._load_bundled_files()
    if sources != _catalog_sources():
        raise RuntimeError("Source catalogs changed during SQLite generation")
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)

    # Build off to the side; never publish a partial or invalid database.
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        temporary = Path(directory) / destination.name
        with closing(sqlite3.connect(temporary)) as connection, connection:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.executescript(_SCHEMA + LOOKUP_SCHEMA)
            lookup = LookupBuilder(connection)
            connection.executemany(
                "INSERT INTO catalog_sources VALUES (?, ?)", sources.items()
            )
            ids: dict[int, int] = {}
            string_ids: dict[str, int] = {}
            modality_ids: dict[tuple, int] = {}
            pending: list[dict] = []
            block_id = 1

            def string_id(value: str) -> int:
                if value not in string_ids:
                    key = len(string_ids) + 1
                    connection.execute(
                        "INSERT INTO strings VALUES (?, ?)", (key, value)
                    )
                    string_ids[value] = key
                return string_ids[value]

            def modality_id(value: tuple) -> int:
                if value not in modality_ids:
                    key = len(modality_ids) + 1
                    connection.execute(
                        "INSERT INTO modality_lists VALUES (?, ?)",
                        (
                            key,
                            json.dumps(
                                list(value),
                                ensure_ascii=False,
                                separators=(",", ":"),
                            ),
                        ),
                    )
                    modality_ids[value] = key
                return modality_ids[value]

            def flush_block() -> None:
                nonlocal block_id
                if not pending:
                    return
                payload = zlib.compress(
                    json.dumps(
                        pending, ensure_ascii=False, separators=(",", ":")
                    ).encode("utf-8"),
                    level=9,
                )
                connection.execute(
                    "INSERT INTO capability_blocks VALUES (?, ?, ?)",
                    (block_id, payload, len(pending)),
                )
                pending.clear()
                block_id += 1

            def capability_id(capability: Capability) -> int:
                key = id(capability)
                if key not in ids:
                    record_id = len(ids) + 1
                    columns, remainder = _split_record(
                        _stored_record(capability), string_id, modality_id
                    )
                    placeholders = ", ".join("?" * (3 + len(CAPABILITY_COLUMNS)))
                    connection.execute(
                        f"INSERT INTO capabilities VALUES ({placeholders})",
                        (record_id, block_id, len(pending), *columns),
                    )
                    ids[key] = record_id
                    lookup.add(record_id, capability)
                    if capability.regions is not None:
                        connection.execute(
                            "INSERT INTO record_regions VALUES (?, ?)",
                            (
                                record_id,
                                json.dumps(
                                    capability.regions.to_dict(),
                                    ensure_ascii=False,
                                    separators=(",", ":"),
                                ),
                            ),
                        )
                    pending.append(remainder)
                    if len(pending) == _BLOCK_SIZE:
                        flush_block()
                return ids[key]

            for provider_order, (provider, models) in enumerate(
                registry._by_provider.items()
            ):
                provider_id = provider_order + 1
                connection.execute(
                    "INSERT INTO providers VALUES (?, ?, ?)",
                    (provider_id, provider, provider_order),
                )
                for order, (key, cap) in enumerate(models.items()):
                    connection.execute(
                        "INSERT INTO model_entries VALUES (?, ?, ?, ?)",
                        (provider_id, string_id(key), capability_id(cap), order),
                    )

            for order, (key, cap) in enumerate(registry._models.items()):
                connection.execute(
                    "INSERT INTO flat_entries VALUES (?, ?, ?)",
                    (string_id(key), capability_id(cap), order),
                )
            flush_block()
            lookup.finish()
            connection.executemany(
                "INSERT INTO alias_entries VALUES (?, ?)",
                (
                    (string_id(alias), string_id(model_key))
                    for alias, model_key in registry._alias_index.items()
                ),
            )
            connection.executemany(
                "INSERT INTO provider_files VALUES (?, ?)",
                (
                    (provider, filename)
                    for provider, filenames in registry._catalog_files_by_provider.items()
                    for filename in sorted(filenames)
                ),
            )
            connection.commit()
            connection.execute("VACUUM")
        check_catalog(temporary)
        size = temporary.stat().st_size
        if size > 100 * 1024 * 1024:
            raise RuntimeError(
                f"SQLite catalog is {size / (1024 * 1024):.1f} MiB; "
                "exceeds GitHub's 100 MiB file limit"
            )
        temporary.replace(destination)
