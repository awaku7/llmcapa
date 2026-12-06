"""Lazy, read-only access to the bundled capability index."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import zlib
from collections.abc import Mapping
from contextlib import ExitStack, closing, contextmanager, nullcontext
from importlib import resources
from pathlib import Path
from threading import RLock

from ._masters import expand_endpoints, expand_profile_refs, expand_tool_search
from .models import Capability, RegionCapability

_READ_ERRORS = (OSError, sqlite3.Error, ValueError, KeyError, TypeError, zlib.error)

_STAMP_VERSION = 1
# Decoded capabilities double as an identity map whose mutations stay
# visible to later searches, so entries cannot simply be dropped; past
# this many records the oldest decodes go first.
_OBJECT_CACHE_LIMIT = 8192

# Universal record fields stored as columns on the capabilities table in
# schema version 5, in table order (docs/SQLITE_CATALOG_COLUMNS_DESIGN.md).
# The block JSON keeps only the remainder of each record.
SUPPORTS_FIELDS = (
    "supports_function_calling",
    "supports_json_mode",
    "supports_streaming",
    "supports_vision",
    "supports_reasoning",
    "supports_chat_completion",
    "supports_responses_api",
    "supports_reasoning_effort",
    "supports_thinking_budget",
    "supports_anthropic_api",
    "supports_google_api",
    "supports_fim",
    "supports_realtime",
    "supports_json_schema",
    "supports_thinking_level",
    "supports_tool_search",
    "supports_reasoning_mode",
    "supports_interactions_api",
)
CAPABILITY_COLUMNS = (
    "display_name_id",
    "context_window",
    "max_output_tokens",
    "deprecated",
    *SUPPORTS_FIELDS,
    "license_type_id",
    "tokenizer_name_id",
    "knowledge_cutoff",
    "price_input_per_1m",
    "price_output_per_1m",
    "price_currency_id",
    "input_modalities_id",
    "output_modalities_id",
)
_CAPABILITY_COLUMN_SQL = ", ".join(CAPABILITY_COLUMNS)
_CAPABILITY_COLUMN_SQL_C = ", ".join(f"c.{name}" for name in CAPABILITY_COLUMNS)


def _windows_change_time_ns(path):
    """Return the NTFS change time of *path* in nanoseconds, or None.

    ``st_ctime`` is the creation time on Windows, so it cannot prove a
    file was not rewritten. The ``ChangeTime`` in ``FILE_BASIC_INFO``
    advances on content and metadata writes and cannot be restored with
    ``SetFileTime``, which makes it the ctime analogue the stamp needs.
    """
    try:
        import ctypes
        from ctypes import wintypes

        class FileBasicInfo(ctypes.Structure):
            _fields_ = [
                ("creation_time", ctypes.c_longlong),
                ("last_access_time", ctypes.c_longlong),
                ("last_write_time", ctypes.c_longlong),
                ("change_time", ctypes.c_longlong),
                ("file_attributes", wintypes.DWORD),
            ]

        kernel32 = ctypes.windll.kernel32
        kernel32.CreateFileW.restype = ctypes.c_void_p
        kernel32.CreateFileW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HANDLE,
        ]
        kernel32.GetFileInformationByHandleEx.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        handle = kernel32.CreateFileW(
            str(path),
            0x00000080,  # FILE_READ_ATTRIBUTES
            0x00000001 | 0x00000002 | 0x00000004,  # share read/write/delete
            None,
            3,  # OPEN_EXISTING
            0x00000080,  # FILE_ATTRIBUTE_NORMAL
            None,
        )
        if not handle or handle == ctypes.c_void_p(-1).value:
            return None
        try:
            info = FileBasicInfo()
            if not kernel32.GetFileInformationByHandleEx(
                handle, 0, ctypes.byref(info), ctypes.sizeof(info)
            ):
                return None
            return info.change_time * 100
        finally:
            kernel32.CloseHandle(handle)
    except Exception:  # noqa: BLE001 - any failure means "no stamp shortcut"
        return None


def _error_text(exc):
    """One-line, length-capped rendering of a read failure for diagnostics."""
    return f"{type(exc).__name__}: {exc}".replace("\n", " ")[:120]


def _file_stat(path):
    stat = path.stat()
    if os.name == "nt":
        changed = _windows_change_time_ns(path)
        if changed is None:
            raise OSError("no reliable change timestamp for the catalog stamp")
    else:
        changed = stat.st_ctime_ns
    return [stat.st_size, stat.st_mtime_ns, changed, stat.st_ino]


def _source_stats(directory, database):
    """Stat the database and its source files without reading their content."""
    stats = {"database": _file_stat(database), "sources": {}}
    for entry in sorted(directory.iterdir(), key=lambda e: e.name):
        if entry.name.endswith((".json", ".meta")) and entry.is_file():
            stats["sources"][entry.name] = _file_stat(entry)
    return stats


def _stamp_path():
    return Path.home() / ".llmcapa" / "catalog_index_stamp.json"


def _read_stamp():
    try:
        payload = json.loads(_stamp_path().read_text(encoding="utf-8"))
    except (OSError, ValueError, RuntimeError):
        return {}
    if not isinstance(payload, dict) or payload.get("version") != _STAMP_VERSION:
        return {}
    databases = payload.get("databases")
    return databases if isinstance(databases, dict) else {}


def _write_stamp(database, stats):
    try:
        path = _stamp_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        databases = _read_stamp()
        databases[str(database)] = stats
        payload = {"version": _STAMP_VERSION, "databases": databases}
        temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        temporary.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(temporary, path)
    except (OSError, RuntimeError):
        pass


def _sources_match(directory, database, expected):
    """Verify the bundled sources still match the database fingerprints.

    A stat stamp recorded after a successful hash verification lets later
    processes skip re-reading every source file. Any stat change (size,
    mtime, ctime, or inode of the database or a source) falls back to the
    authoritative sha256 comparison, so refreshed or edited sources are
    still detected before the database is trusted.
    """
    try:
        stats = _source_stats(directory, database)
    except OSError:
        stats = None
    if stats is not None and _read_stamp().get(str(database)) == stats:
        return True
    from ._catalog_db import _catalog_sources

    if expected != _catalog_sources():
        return False
    if stats is not None:
        _write_stamp(database, stats)
    return True


_VERSION_RE = re.compile(r"(?<![A-Za-z])(\d+(?:\.\d+)+|\d+)(?![A-Za-z])")


def parse_numeric_name(value: str):
    text = value.strip().lower()
    match = _VERSION_RE.search(text)
    if match is None:
        return None
    version = tuple(int(part) for part in match.group(1).split("."))
    shape = text[: match.start()] + "<version>" + text[match.end() :]
    return shape, version


def _prefix_end(prefix: str):
    for position in range(len(prefix) - 1, -1, -1):
        if ord(prefix[position]) < 0x10FFFF:
            return prefix[:position] + chr(ord(prefix[position]) + 1)
    return None


def lookup_names(capability):
    """Yield normalized lookup names with numeric shapes."""
    names = [("model", capability.model_id)]
    if capability.display_name:
        names.append(("display", capability.display_name))
    for alias in capability.aliases or []:
        names.append(("alias", str(alias)))
        if str(alias).strip() != str(alias):
            names.append(("alias_exact", str(alias).strip()))
    for kind, name in names:
        parsed = parse_numeric_name(name) if kind in ("model", "alias") else None
        yield kind, name.lower(), parsed[0] if parsed else None


# Store full names and numeric shapes once in compressed, bounded posting blocks.
# The short bucket is the only text key in the SQLite B-tree.
LOOKUP_SCHEMA = """
CREATE TABLE lookup_blocks (
    kind TEXT NOT NULL,
    bucket TEXT NOT NULL,
    ordinal INTEGER NOT NULL,
    payload BLOB NOT NULL,
    PRIMARY KEY (kind, bucket, ordinal)
) WITHOUT ROWID;
"""
_BUCKET_LENGTH = 4
_LOOKUP_BLOCK_SIZE = 4096


class LookupBuilder:
    """Build a compact name index without duplicating long strings in B-trees."""

    def __init__(self, conn):
        self.conn = conn
        self.pending = {}
        self.ordinals = {}

    def _write(self, key, rows):
        if not rows:
            return
        ordinal = self.ordinals.get(key, 0)
        payload = zlib.compress(
            json.dumps(
                sorted(set(rows)), ensure_ascii=False, separators=(",", ":")
            ).encode("utf-8"),
            level=9,
        )
        self.conn.execute(
            "INSERT INTO lookup_blocks VALUES (?, ?, ?, ?)", (*key, ordinal, payload)
        )
        self.ordinals[key] = ordinal + 1
        rows.clear()

    def _add(self, kind, name, record_id, is_alias):
        key = (kind, name[:_BUCKET_LENGTH])
        rows = self.pending.setdefault(key, [])
        rows.append((name, record_id, is_alias))
        if len(rows) >= _LOOKUP_BLOCK_SIZE:
            self._write(key, rows)

    def add(self, record_id, capability):
        for kind, name, shape in lookup_names(capability):
            self._add("name", name, record_id, kind in ("alias", "alias_exact"))
            if shape is not None:
                self._add("shape", shape, record_id, False)

    def finish(self):
        for key, rows in self.pending.items():
            self._write(key, rows)
        self.pending.clear()


def _decode_lookup_block(payload):
    rows = json.loads(zlib.decompress(payload))
    if not isinstance(rows, list):
        raise TypeError("Invalid lookup block")
    for name, record_id, is_alias in rows:
        if not isinstance(name, str) or not isinstance(record_id, int):
            raise TypeError("Invalid lookup record")
        yield name, record_id, is_alias


def candidate_ids(conn, kind, term):
    bucket = term[:_BUCKET_LENGTH]
    args = ["shape" if kind == "numeric" else "name", bucket]
    if kind == "prefix" and len(term) < _BUCKET_LENGTH:
        where = "kind = ? AND bucket >= ?"
        end = _prefix_end(bucket)
        if end is not None:
            where += " AND bucket < ?"
            args.append(end)
    else:
        where = "kind = ? AND bucket = ?"
    result = set()
    for (payload,) in conn.execute(
        f"SELECT payload FROM lookup_blocks WHERE {where}", args
    ):
        for name, record_id, is_alias in _decode_lookup_block(payload):
            if kind == "prefix":
                matches = name.startswith(term)
            else:
                matches = name == term and (kind != "alias" or is_alias)
            if matches:
                result.add(record_id)
    return result


class CatalogIndex:
    """Share decoded capabilities across flat and provider-scoped indexes."""

    def __init__(self, database: Path) -> None:
        self.database = database
        self._lock = RLock()
        self._objects: dict[int, Capability] = {}
        self._block_id = None
        self._block = []
        self._fallback = None
        self._batch_stack = None
        self._batch_connection = None
        self._batch_metadata = {}
        self._batch_owners = None
        self._schema_version = 1
        self._fallback_reason = None
        self._candidate_failures = 0
        self._last_candidate_error = None
        self._modality_lists = None
        self._string_values = {}

    def _note_fallback(self, exc):
        if self._fallback_reason is None:
            self._fallback_reason = _error_text(exc)

    def _note_candidate_failure(self, exc):
        self._candidate_failures += 1
        self._last_candidate_error = _error_text(exc)

    def diagnostics(self):
        """Report silent degradations: JSON fallback use and candidate failures."""
        return {
            "schema_version": self._schema_version,
            "using_json_fallback": self._fallback is not None,
            "fallback_reason": self._fallback_reason,
            "candidate_failures": self._candidate_failures,
            "last_candidate_error": self._last_candidate_error,
        }

    def _connect(self):
        if self._batch_stack is None:
            return closing(
                sqlite3.connect(self.database.as_uri() + "?mode=ro", uri=True)
            )
        if self._batch_connection is None:
            self._batch_connection = self._batch_stack.enter_context(
                closing(sqlite3.connect(self.database.as_uri() + "?mode=ro", uri=True))
            )
        return nullcontext(self._batch_connection)

    @contextmanager
    def batch(self):
        """Reuse a read-only connection during cache registration, then close it."""
        with self._lock:
            if self._batch_stack is not None:
                yield
                return
            with ExitStack() as stack:
                self._batch_stack = stack
                try:
                    yield
                finally:
                    self._batch_connection = None
                    self._batch_stack = None
                    self._batch_metadata.clear()
                    self._batch_owners = None

    @classmethod
    def open(cls):
        """Return a usable snapshot, or None when JSON must remain authoritative."""
        directory = resources.files("llmcapa.data")
        if not isinstance(directory, Path):
            return None
        database = (directory / "catalog.sqlite3").resolve()
        if not database.is_file():
            return None
        reader = cls(database)
        try:
            db_time = database.stat().st_mtime_ns
            marker = directory / ".catalog.sqlite3.stale"
            if marker.exists() and marker.stat().st_mtime_ns >= db_time:
                return None
            # Verify authoritative content once per reader, not on each lookup.
            with reader._connect() as conn:
                version = conn.execute("PRAGMA user_version").fetchone()
                if version not in ((1,), (2,), (3,), (4,), (5,)):
                    return None
                reader._schema_version = version[0]
                if reader._schema_version >= 2:
                    conn.execute(
                        "SELECT kind, bucket, ordinal, payload FROM lookup_blocks LIMIT 0"
                    )
                if reader._schema_version >= 5:
                    conn.execute(
                        f"SELECT {_CAPABILITY_COLUMN_SQL} FROM capabilities LIMIT 0"
                    )
                    reader._modality_lists = {
                        row[0]: tuple(json.loads(row[1]))
                        for row in conn.execute("SELECT id, value FROM modality_lists")
                    }
                expected = dict(
                    conn.execute("SELECT filename, sha256 FROM catalog_sources")
                )
                if not _sources_match(directory, database, expected):
                    return None
                reader.source_fingerprints = expected
                reader.providers = [
                    row[0]
                    for row in conn.execute(
                        "SELECT provider FROM providers ORDER BY ordinal"
                    )
                ]
                reader.provider_files = {}
                for provider, filename in conn.execute(
                    "SELECT provider, filename FROM provider_files"
                ):
                    reader.provider_files.setdefault(provider, set()).add(filename)
                # Check the query schema without reading or decoding model data.
                for table, columns in (
                    ("models", "provider, model_key, capability_id, ordinal"),
                    ("flat_models", "model_key, capability_id, ordinal"),
                    ("aliases", "alias, model_key"),
                    ("capabilities", "id, block_id, position"),
                    ("capability_blocks", "id, payload"),
                ):
                    conn.execute(f"SELECT {columns} FROM {table} LIMIT 0")
        except _READ_ERRORS:
            return None
        return reader

    def _string_value(self, conn, string_id):
        value = self._string_values.get(string_id)
        if value is None:
            row = conn.execute(
                "SELECT value FROM strings WHERE id = ?", (string_id,)
            ).fetchone()
            if row is None:
                raise ValueError("Missing catalog string")
            value = row[0]
            self._string_values[string_id] = value
        return value

    def _merge_columns(self, conn, record, columns):
        """Rebuild a full record from its block remainder and column values."""
        merged = dict(record)
        values = dict(zip(CAPABILITY_COLUMNS, columns))
        for name in ("knowledge_cutoff", "context_window", "max_output_tokens"):
            if values[name] is not None:
                merged[name] = values[name]
        if values["deprecated"] is not None:
            merged["deprecated"] = bool(values["deprecated"])
        for name in SUPPORTS_FIELDS:
            if values[name] is not None:
                merged[name] = bool(values[name])
            elif name not in merged:
                # The stored record carries these keys with None values;
                # a NULL column restores that explicit None rather than
                # the dataclass default.
                merged[name] = None
        for name, column in (
            ("display_name", "display_name_id"),
            ("license_type", "license_type_id"),
            ("tokenizer_name", "tokenizer_name_id"),
        ):
            if values[column] is not None:
                merged[name] = self._string_value(conn, values[column])
        for name, column in (
            ("input_modalities", "input_modalities_id"),
            ("output_modalities", "output_modalities_id"),
        ):
            if values[column] is not None:
                merged[name] = list(self._modality_lists[values[column]])
        if values["price_currency_id"] is not None:
            pricing = dict(merged.get("pricing") or {})
            if values["price_input_per_1m"] is not None:
                pricing["input_per_1m"] = values["price_input_per_1m"]
            if values["price_output_per_1m"] is not None:
                pricing["output_per_1m"] = values["price_output_per_1m"]
            pricing["currency"] = self._string_value(conn, values["price_currency_id"])
            merged["pricing"] = pricing
        return merged

    def _capability(self, conn, record_id, block_id, position, columns=None):
        cap = self._objects.get(record_id)
        if cap is not None:
            return cap
        if block_id != self._block_id:
            row = conn.execute(
                "SELECT payload FROM capability_blocks WHERE id = ?", (block_id,)
            ).fetchone()
            if row is None:
                raise ValueError("Missing capability block")
            block = json.loads(zlib.decompress(row[0]))
            if not isinstance(block, list):
                raise ValueError("Invalid capability block")
            self._block = block
            self._block_id = block_id
        if not 0 <= position < len(self._block):
            raise ValueError("Invalid capability position")
        record = self._block[position]
        if not isinstance(record, dict):
            raise TypeError("Invalid capability record")
        if self._schema_version >= 5:
            if columns is None:
                columns = conn.execute(
                    f"SELECT {_CAPABILITY_COLUMN_SQL} FROM capabilities "
                    "WHERE id = ?",
                    (record_id,),
                ).fetchone()
            record = self._merge_columns(conn, record, columns)
        try:
            cap = expand_endpoints(
                expand_tool_search(Capability.from_dict(expand_profile_refs(record)))
            )
        except AttributeError as exc:
            raise ValueError("Invalid nested capability record") from exc
        self._objects[record_id] = cap
        while len(self._objects) > _OBJECT_CACHE_LIMIT:
            self._objects.pop(next(iter(self._objects)))
        return cap

    def _json_index(self, table, provider):
        if self._fallback is None:
            # Import lazily to keep the JSON-only builder independent.
            from .registry import Registry

            registry = Registry()
            registry._load_bundled_files()
            self._fallback = registry
        if table == "models":
            return self._fallback._by_provider.get(provider, {})
        if table == "aliases":
            return self._fallback._alias_index
        return self._fallback._models

    def read(self, table, provider=None, key=None, keys_only=False):
        """Read an index in registry insertion order."""
        key_column = "alias" if table == "aliases" else "model_key"
        columns = f"i.{key_column}"
        join = ""
        if not keys_only:
            if table == "aliases":
                columns += ", i.model_key"
            else:
                columns += ", c.id, c.block_id, c.position"
                if self._schema_version >= 5:
                    columns += f", {_CAPABILITY_COLUMN_SQL_C}"
                join = " JOIN capabilities AS c ON c.id = i.capability_id"
        conditions = []
        args = []
        if provider is not None:
            conditions.append("i.provider = ?")
            args.append(provider)
        if key is not None:
            conditions.append(f"i.{key_column} = ?")
            args.append(key)
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        order = "" if table == "aliases" else " ORDER BY i.ordinal"
        with self._lock:
            if self._fallback is None:
                try:
                    with self._connect() as conn:
                        rows = conn.execute(
                            f"SELECT {columns} FROM {table} AS i{join}{where}{order}",
                            args,
                        )
                        if keys_only or table == "aliases":
                            return list(rows)
                        rows = list(rows)
                        # Materialize block by block so each block is
                        # parsed once, then restore the query order.
                        materialized = [None] * len(rows)
                        for index in sorted(range(len(rows)), key=lambda j: rows[j][2]):
                            row = rows[index]
                            materialized[index] = (
                                row[0],
                                self._capability(
                                    conn,
                                    row[1],
                                    row[2],
                                    row[3],
                                    row[4:] if len(row) > 4 else None,
                                ),
                            )
                        return materialized
                except _READ_ERRORS as exc:
                    self._note_fallback(exc)
            fallback = self._json_index(table, provider)
            if key is not None:
                items = [(key, fallback[key])] if key in fallback else []
            else:
                items = fallback.items()
            if keys_only:
                return [(name,) for name, _ in items]
            return list(items)

    def registration_metadata(self, table, provider):
        """Load only keys and IDs once per index during bulk registration."""
        with self._lock:
            if self._batch_stack is None or self._fallback is not None:
                return None
            cache_key = (table, provider)
            if cache_key not in self._batch_metadata:
                columns = (
                    "alias, model_key"
                    if table == "aliases"
                    else "model_key, capability_id"
                )
                where = " WHERE provider = ?" if provider is not None else ""
                args = [provider] if provider is not None else []
                try:
                    with self._connect() as conn:
                        self._batch_metadata[cache_key] = dict(
                            conn.execute(f"SELECT {columns} FROM {table}{where}", args)
                        )
                except _READ_ERRORS as exc:
                    self._note_fallback(exc)
                    self._json_index(table, provider)
                    return None
            return self._batch_metadata[cache_key]

    def registration_provider(self, record_id):
        """Resolve a flat record's provider without decoding its payload."""
        with self._lock:
            if self._fallback is not None:
                return None
            cap = self._objects.get(record_id)
            if cap is not None:
                return cap.provider
            if self._batch_owners is None:
                try:
                    with self._connect() as conn:
                        self._batch_owners = dict(
                            conn.execute("SELECT capability_id, provider FROM models")
                        )
                except _READ_ERRORS as exc:
                    self._note_fallback(exc)
                    self._json_index("flat_models", None)
                    return None
            # A flat-only record may not be in the scoped index. Its caller
            # must fall back to decoding that individual capability.
            return self._batch_owners.get(record_id)

    def candidate_ids(self, kind, term):
        """Find potential matches without decompressing capability payloads."""
        if self._schema_version < 2 or self._fallback is not None:
            return None
        with self._lock:
            try:
                with self._connect() as conn:
                    return candidate_ids(conn, kind, term)
            except _READ_ERRORS as exc:
                self._note_candidate_failure(exc)
                return None

    def bundled_regions(self, provider, key):
        """Read a bundled record's regions without decoding its payload."""
        if self._schema_version < 4 or self._fallback is not None:
            return None
        with self._lock:
            try:
                with self._connect() as conn:
                    row = conn.execute(
                        "SELECT r.regions FROM models AS m"
                        " JOIN record_regions AS r"
                        " ON r.capability_id = m.capability_id"
                        " WHERE m.provider = ? AND m.model_key = ?",
                        (provider, key),
                    ).fetchone()
            except _READ_ERRORS as exc:
                self._note_candidate_failure(exc)
                return None
        if row is None:
            return None
        try:
            return RegionCapability.from_dict(json.loads(row[0]))
        except (TypeError, ValueError):
            return None

    def matching_items(self, table, provider, candidate_ids, updates, excluded):
        """Read candidates in base order, then append new overlay keys."""
        if candidate_ids is None:
            combined = {
                key: value
                for key, value in self.read(table, provider)
                if key not in excluded or key in updates
            }
            combined.update(updates)
            return combined.items()
        where = " WHERE i.provider = ?" if provider is not None else ""
        args = [provider] if provider is not None else []
        with self._lock:
            if self._fallback is None:
                try:
                    with self._connect() as conn:
                        rows = list(
                            conn.execute(
                                "SELECT i.model_key, c.id, c.block_id, c.position "
                                f"FROM {table} AS i JOIN capabilities AS c "
                                f"ON c.id = i.capability_id{where} ORDER BY i.ordinal",
                                args,
                            )
                        )
                        wanted = [
                            index
                            for index, row in enumerate(rows)
                            if row[0] not in updates
                            and row[0] not in excluded
                            and (row[1] in candidate_ids or row[1] in self._objects)
                        ]
                        # Fetch schema-5 column values only for the rows
                        # being materialized; the scan above stays narrow.
                        columns_by_id = {}
                        if self._schema_version >= 5 and wanted:
                            ids = sorted({rows[index][1] for index in wanted})
                            for start in range(0, len(ids), 500):
                                chunk = ids[start : start + 500]
                                marks = ", ".join("?" * len(chunk))
                                for row in conn.execute(
                                    "SELECT id, "
                                    f"{_CAPABILITY_COLUMN_SQL} FROM capabilities "
                                    f"WHERE id IN ({marks})",
                                    chunk,
                                ):
                                    columns_by_id[row[0]] = row[1:]
                        decoded = {}
                        for index in sorted(wanted, key=lambda j: rows[j][2]):
                            row = rows[index]
                            # Already decoded objects may have been mutated by callers.
                            decoded[index] = self._capability(
                                conn,
                                row[1],
                                row[2],
                                row[3],
                                columns_by_id.get(row[1]),
                            )
                        result = {}
                        for index, row in enumerate(rows):
                            key = row[0]
                            if key in updates:
                                result[key] = updates[key]
                            elif index in decoded:
                                result[key] = decoded[index]
                        result.update(updates)
                        return result.items()
                except _READ_ERRORS as exc:
                    self._note_fallback(exc)
            combined = {
                key: value
                for key, value in self._json_index(table, provider).items()
                if key not in excluded or key in updates
            }
            combined.update(updates)
            return combined.items()

    def filter_entries(self, providers, conditions):
        """Materialize provider entries matching schema-5 column conditions.

        Each condition is an (expression, operator, value) triple tested
        against the capabilities columns. Returns capabilities in
        registry order (per provider, by ordinal), or None when the
        index cannot serve the query (older schema or JSON fallback).
        """
        if self._schema_version < 5 or self._fallback is not None:
            return None
        clauses = []
        args = []
        for expression, operator, value in conditions:
            clauses.append(f"{expression} {operator} ?")
            args.append(value)
        where = (" AND " + " AND ".join(clauses)) if clauses else ""
        result = []
        with self._lock:
            try:
                with self._connect() as conn:
                    for provider in providers:
                        rows = list(
                            conn.execute(
                                "SELECT i.model_key, c.id, c.block_id, "
                                f"c.position, {_CAPABILITY_COLUMN_SQL_C} "
                                "FROM models AS i JOIN capabilities AS c "
                                "ON c.id = i.capability_id "
                                f"WHERE i.provider = ?{where} ORDER BY i.ordinal",
                                [provider, *args],
                            )
                        )
                        decoded = [None] * len(rows)
                        for index in sorted(range(len(rows)), key=lambda j: rows[j][2]):
                            row = rows[index]
                            decoded[index] = self._capability(
                                conn, row[1], row[2], row[3], row[4:]
                            )
                        result.extend(decoded)
            except _READ_ERRORS as exc:
                self._note_fallback(exc)
                return None
        return result

    def index(self, table, provider=None):
        return CatalogMapping(self, table, provider)


class CatalogMapping(Mapping):
    """SQLite-backed mapping with in-memory additions and replacements."""

    def __init__(self, reader, table, provider):
        self.reader = reader
        self.table = table
        self.provider = provider
        self._updates = {}

    def __getitem__(self, key):
        if key in self._updates:
            return self._updates[key]
        if self.table == "aliases":
            metadata = self.reader.registration_metadata(self.table, self.provider)
            if metadata is not None:
                return metadata[key]
        rows = self.reader.read(self.table, self.provider, key=key)
        if not rows:
            raise KeyError(key)
        return rows[0][1]

    def __setitem__(self, key, value):
        self._updates[key] = value

    def __contains__(self, key):
        if key in self._updates:
            return True
        metadata = self.reader.registration_metadata(self.table, self.provider)
        if metadata is not None:
            return key in metadata
        return bool(
            self.reader.read(self.table, self.provider, key=key, keys_only=True)
        )

    def registered_provider(self, key):
        """Return the provider for a flat key, including in-memory overrides."""
        if key in self._updates:
            return self._updates[key].provider
        metadata = self.reader.registration_metadata(self.table, self.provider)
        if metadata is not None:
            if key not in metadata:
                return None
            provider = self.reader.registration_provider(metadata[key])
            if provider is not None:
                return provider
        cap = self.get(key)
        return cap.provider if cap is not None else None

    def setdefault(self, key, default=None):
        try:
            return self[key]
        except KeyError:
            self[key] = default
            return default

    def __iter__(self):
        rows = self.reader.read(self.table, self.provider, keys_only=True)
        keys = dict.fromkeys(row[0] for row in rows)
        keys.update(dict.fromkeys(self._updates))
        return iter(keys)

    def __len__(self):
        return sum(1 for _ in self)

    def items(self):
        combined = dict(self.reader.read(self.table, self.provider))
        combined.update(self._updates)
        return combined.items()

    def values(self):
        return [value for _, value in self.items()]

    def bundled_regions(self, key):
        """Regions of the bundled record behind this mapping, if any."""
        if self.table != "models" or self.provider is None:
            return None
        return self.reader.bundled_regions(self.provider, key)

    def matching_items(self, ids, kind, term):
        return list(
            self.reader.matching_items(
                self.table, self.provider, ids, self._updates, set()
            )
        )

    def matching_values(self, ids, kind, term):
        return [value for _, value in self.matching_items(ids, kind, term)]
