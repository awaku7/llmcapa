"""Resolve catalog master capability profile references for update scripts.

Catalog records may store a capability sub-object field (image, audio,
video, document, embedding, rerank) as a master profile index (see
``llmcapa._masters.CAPABILITY_PROFILES``). Update scripts that need to
inspect or merge an existing sub-object resolve the index through here.
When the master is not importable, references stay unresolved and
callers keep the stored value as-is.
"""

from __future__ import annotations

import copy


def resolve_profile_ref(field: str, ref: int) -> dict | None:
    """Return a copy of the master profile for *field*/*ref*, or None."""
    try:
        from llmcapa._masters import CAPABILITY_PROFILES
    except Exception:  # noqa: BLE001
        return None
    table = CAPABILITY_PROFILES.get(field)
    if table is not None and 0 <= ref < len(table):
        return copy.deepcopy(table[ref])
    return None
