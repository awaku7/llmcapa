"""Resolve catalog master endpoint references for update scripts.

Catalog records may store extra["endpoints"] as master indexes (see
``llmcapa._masters.ENDPOINTS``). Update scripts that need to inspect an
endpoint resolve the index through here. When the master is not
importable, references stay unresolved and callers skip them.
"""

from __future__ import annotations


def resolve_endpoint_ref(ref: int) -> dict | None:
    """Return a copy of the master endpoint for *ref*, or None."""
    try:
        from llmcapa._masters import ENDPOINTS
    except Exception:  # noqa: BLE001
        return None
    if 0 <= ref < len(ENDPOINTS):
        return dict(ENDPOINTS[ref])
    return None
