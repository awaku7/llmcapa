"""Shared test configuration."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from llmcapa import _catalog_index as index_module


@pytest.fixture(scope="session", autouse=True)
def _retain_materialized_capabilities():
    """Keep decoded capabilities cached for the whole test session.

    The runtime object cache is deliberately small because it bounds
    memory for library users, but the test suite scans the full catalog
    again and again, and re-decoding every record for each scan
    dominates the suite's running time. The cache is transparent, so
    retaining the decoded objects does not change what a test observes.
    """
    original = index_module._OBJECT_CACHE_LIMIT
    index_module._OBJECT_CACHE_LIMIT = 1_000_000
    yield
    index_module._OBJECT_CACHE_LIMIT = original
