"""Encrypted backup and restore port."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from mellow.memory.types import BackupManifest
from mellow.ports.memory import ExportManifest


class RestoreManifest(ExportManifest):
    """Safe metadata returned after a validated restore."""


class BackupService(Protocol):
    """Create verified encrypted backups and restore them into a destination."""

    def create_verified_backup(self, destination: Path) -> BackupManifest: ...

    def restore(self, backup: Path, destination: Path) -> RestoreManifest: ...
