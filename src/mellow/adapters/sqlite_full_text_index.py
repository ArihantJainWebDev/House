"""Persistent local full-text candidate adapter."""

from mellow.adapters.retrieval import (
    InMemoryNormalizedFullTextIndex,
    SqliteNormalizedFullTextIndex,
    normalize_candidate_text,
    normalize_full_text,
)

SqliteFullTextIndex = SqliteNormalizedFullTextIndex

__all__ = [
    "InMemoryNormalizedFullTextIndex",
    "SqliteFullTextIndex",
    "SqliteNormalizedFullTextIndex",
    "normalize_candidate_text",
    "normalize_full_text",
]
