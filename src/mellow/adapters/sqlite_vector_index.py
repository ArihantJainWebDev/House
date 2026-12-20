"""Persistent local vector candidate adapter."""

from mellow.adapters.retrieval import InMemoryVectorIndex, SqliteVectorIndex

__all__ = ["InMemoryVectorIndex", "SqliteVectorIndex"]
