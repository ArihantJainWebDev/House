"""Operating-system-backed and deterministic test key providers for M02.

The production provider stores only a DPAPI-protected key blob.  The raw key is
returned to the encryption adapter for immediate use and is never included in
representations, diagnostics, or error messages.  The deterministic provider
is intentionally explicit and is suitable only for offline tests.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import secrets
import sys
from ctypes import wintypes
from pathlib import Path
from typing import Final, Protocol

from mellow.memory.errors import FailureCode, MemoryFailure
from mellow.ports.encryption import ProtectedKey

_KEY_BYTES: Final = 32


class _KeyProtection(Protocol):
    def protect(self, value: bytes) -> bytes: ...

    def unprotect(self, value: bytes) -> bytes: ...


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _blob(value: bytes) -> tuple[_DataBlob, ctypes.Array[ctypes.c_ubyte]]:
    buffer = (ctypes.c_ubyte * len(value)).from_buffer_copy(value)
    return _DataBlob(len(value), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))), buffer


class _WindowsDpapiProtection:
    """Small ctypes boundary around the current Windows user's DPAPI."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise RuntimeError("DPAPI is available only on Windows")
        try:
            self._crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
            self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            self._crypt32.CryptProtectData.argtypes = [
                ctypes.POINTER(_DataBlob),
                wintypes.LPCWSTR,
                ctypes.POINTER(_DataBlob),
                wintypes.LPVOID,
                wintypes.LPVOID,
                wintypes.DWORD,
                ctypes.POINTER(_DataBlob),
            ]
            self._crypt32.CryptProtectData.restype = wintypes.BOOL
            self._crypt32.CryptUnprotectData.argtypes = [
                ctypes.POINTER(_DataBlob),
                ctypes.POINTER(wintypes.LPWSTR),
                ctypes.POINTER(_DataBlob),
                wintypes.LPVOID,
                wintypes.LPVOID,
                wintypes.DWORD,
                ctypes.POINTER(_DataBlob),
            ]
            self._crypt32.CryptUnprotectData.restype = wintypes.BOOL
            self._kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
            self._kernel32.LocalFree.restype = wintypes.HLOCAL
        except (AttributeError, OSError) as exc:
            raise RuntimeError("Windows key protection is unavailable") from exc

    def _call(self, function: object, value: bytes) -> bytes:
        input_blob, input_buffer = _blob(value)
        output_blob = _DataBlob()
        try:
            if not function(ctypes.byref(input_blob), None, None, None, None, 0, ctypes.byref(output_blob)):
                raise OSError(ctypes.get_last_error())
            if not output_blob.pbData or output_blob.cbData <= 0:
                raise OSError("empty protected key")
            return ctypes.string_at(output_blob.pbData, output_blob.cbData)
        finally:
            if output_blob.pbData:
                self._kernel32.LocalFree(output_blob.pbData)

    def protect(self, value: bytes) -> bytes:
        return self._call(self._crypt32.CryptProtectData, value)

    def unprotect(self, value: bytes) -> bytes:
        return self._call(self._crypt32.CryptUnprotectData, value)


class WindowsDpapiKeyProvider:
    """Persist one user-profile-protected key for one fresh M02 store.

    An existing key file is never replaced.  ``load_existing`` is deliberately
    separate from ``load_or_create`` so an existing encrypted store cannot be
    made to look empty after its key is lost.
    """

    def __init__(self, path: Path | str, *, key_reference: str = "windows-dpapi") -> None:
        self._path = Path(path)
        self._key_reference = _safe_reference(key_reference)
        try:
            self._protection: _KeyProtection = _WindowsDpapiProtection()
        except Exception as exc:  # noqa: BLE001 - convert platform details to a safe failure
            raise MemoryFailure(FailureCode.KEY_UNAVAILABLE, detail=exc) from exc

    @property
    def key_reference(self) -> str:
        return self._key_reference

    def load_or_create(self) -> ProtectedKey:
        if self._path.exists():
            return self.load_existing()
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            raw = secrets.token_bytes(_KEY_BYTES)
            protected = self._protection.protect(raw)
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            if hasattr(os, "O_BINARY"):
                flags |= os.O_BINARY
            descriptor = os.open(self._path, flags, 0o600)
            try:
                with os.fdopen(descriptor, "wb") as stream:
                    descriptor = -1
                    stream.write(protected)
                    stream.flush()
                    os.fsync(stream.fileno())
            finally:
                if descriptor != -1:
                    os.close(descriptor)
            return ProtectedKey(raw)
        except FileExistsError:
            return self.load_existing()
        except MemoryFailure:
            raise
        except (OSError, RuntimeError, ValueError) as exc:
            raise MemoryFailure(FailureCode.KEY_UNAVAILABLE, detail=exc) from exc

    def load_existing(self) -> ProtectedKey:
        try:
            protected = self._path.read_bytes()
            if not protected:
                raise ValueError("empty protected key")
            raw = self._protection.unprotect(protected)
            if len(raw) not in (16, 24, 32):
                raise ValueError("invalid protected key length")
            return ProtectedKey(raw)
        except MemoryFailure:
            raise
        except (OSError, RuntimeError, ValueError) as exc:
            raise MemoryFailure(FailureCode.KEY_UNAVAILABLE, detail=exc) from exc

    def __repr__(self) -> str:
        return f"{type(self).__name__}(path={str(self._path)!r}, key_reference={self._key_reference!r})"


class DeterministicFakeKeyProvider:
    """Deterministic key provider for offline tests; never use in production."""

    def __init__(self, seed: bytes | str = b"m02-offline-test-key", *, key_reference: str = "fake-m02") -> None:
        if isinstance(seed, str):
            seed = seed.encode("utf-8")
        if not isinstance(seed, bytes) or not seed:
            raise ValueError("fake key seed must be non-empty")
        self._seed_digest = hashlib.sha256(seed).digest()
        self._key_reference = _safe_reference(key_reference)

    @property
    def key_reference(self) -> str:
        return self._key_reference

    def _key(self) -> ProtectedKey:
        return ProtectedKey(hashlib.sha256(b"m02/aes-gcm/fake-key/" + self._seed_digest).digest())

    def load_or_create(self) -> ProtectedKey:
        return self._key()

    def load_existing(self) -> ProtectedKey:
        return self._key()

    def __repr__(self) -> str:
        return f"{type(self).__name__}(key_reference={self._key_reference!r})"


FakeKeyProvider = DeterministicFakeKeyProvider
PlatformKeyProvider = WindowsDpapiKeyProvider


def _safe_reference(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or any(char in value for char in "\x00\r\n"):
        raise ValueError("key reference must be safe text")
    return value.strip()


__all__ = [
    "DeterministicFakeKeyProvider",
    "FakeKeyProvider",
    "PlatformKeyProvider",
    "WindowsDpapiKeyProvider",
]
